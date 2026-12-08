document.addEventListener("DOMContentLoaded", () => {
    let activeContainer = null;
    const script=document.querySelector('script[data-docx-url][data-jszip-url]');
    let wordLibraries;
    function loadScript(url) {
        return new Promise((resolve,reject)=>{
            if(!url) {reject(new Error('Bibliothèque d’aperçu indisponible.'));return;}
            const asset=document.createElement('script');asset.src=url;
            asset.onload=resolve;asset.onerror=()=>{asset.remove();reject(new Error('Chargement de l’aperçu Word impossible.'));};
            document.head.append(asset);
        });
    }
    function loadWordLibraries() {
        if(window.docx?.renderAsync && window.JSZip) return Promise.resolve();
        if(!wordLibraries) wordLibraries=(window.JSZip ? Promise.resolve() : loadScript(script?.dataset.jszipUrl))
            .then(()=>window.docx?.renderAsync ? undefined : loadScript(script?.dataset.docxUrl))
            .catch(error=>{wordLibraries=null;throw error;});
        return wordLibraries;
    }
    async function wordPreviewContent(blob) {
        // docx-preview does not render table cells wrapped in content controls.
        // Unwrap controls in the in-memory preview copy only, preserving all content.
        const zip=await window.JSZip.loadAsync(blob);
        const ns='http://schemas.openxmlformats.org/wordprocessingml/2006/main';
        let changed=false;
        for(const part of Object.values(zip.files).filter(file=>/^word\/(document|header\d+|footer\d+)\.xml$/.test(file.name))) {
            const xml=new DOMParser().parseFromString(await part.async('string'),'application/xml');
            const controls=[...xml.getElementsByTagNameNS(ns,'sdt')];
            for(const control of controls.reverse()) {
                const content=[...control.children].find(child=>child.namespaceURI===ns && child.localName==='sdtContent');
                if(content) {control.replaceWith(...content.childNodes);changed=true;}
            }
            if(controls.length) zip.file(part.name,new XMLSerializer().serializeToString(xml));
        }
        return changed ? zip.generateAsync({type:'blob'}) : blob;
    }
    async function renderWord(url,popover) {
        const [response]=await Promise.all([fetch(url,{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(20000)}),loadWordLibraries()]);
        if(!response.ok) throw new Error(`HTTP ${response.status}`);
        const blob=await response.blob();
        const frame=document.createElement('iframe');frame.className='document-apercu-contenu';frame.title='Aperçu Word';
        frame.setAttribute('sandbox','allow-same-origin');
        const ready=new Promise(resolve=>frame.addEventListener('load',resolve,{once:true}));
        frame.srcdoc=`<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data: blob:; font-src data: blob:; style-src 'unsafe-inline'"><style>body{margin:0;background:#edf0ee} .docx-wrapper{padding:12px!important}</style></head><body><div id="word"></div></body></html>`;
        popover.replaceChildren(frame);
        await ready;
        const host=frame.contentDocument.getElementById('word');
        await window.docx.renderAsync(await wordPreviewContent(blob),host,null,{useBase64URL:true,renderAltChunks:false,ignoreLastRenderedPageBreak:false});
        // Preserve the deadline label as one typographic unit, including split Word runs.
        for(const paragraph of host.querySelectorAll('p')) {
            const label=/Date\s+limite\s+d[’']instruction\s*:?/i.exec(paragraph.textContent);
            if(!label) continue;
            const nodes=frame.contentDocument.createTreeWalker(paragraph,NodeFilter.SHOW_TEXT);
            let offset=0;
            while(nodes.nextNode()) {
                const text=nodes.currentNode, start=offset;offset+=text.textContent.length;
                text.textContent=[...text.textContent].map((char,index)=>
                    start+index>=label.index && start+index<label.index+label[0].length && /\s/.test(char) ? '\u00a0' : char).join('');
            }
        }
        // Keep a UNC path together when it fits; wrap long paths as their own block.
        const walker=frame.contentDocument.createTreeWalker(host,NodeFilter.SHOW_TEXT);
        const paths=[];while(walker.nextNode()) if(/\\\\[^\s]+/.test(walker.currentNode.textContent)) paths.push(walker.currentNode);
        for(const text of paths) {
            const fragment=frame.contentDocument.createDocumentFragment();
            const pattern=/\\\\[^\s]+/g;let offset=0;
            for(const match of text.textContent.matchAll(pattern)) {
                fragment.append(text.textContent.slice(offset,match.index));
                const path=frame.contentDocument.createElement('span');path.textContent=match[0];
                path.style.cssText='display:inline-block;max-width:100%;overflow-wrap:anywhere;word-break:normal;vertical-align:top';
                fragment.append(path);offset=match.index+match[0].length;
            }
            fragment.append(text.textContent.slice(offset));text.replaceWith(fragment);
        }
        await frame.contentDocument.fonts.ready;
        const firstPage = host.querySelector('section.docx');
        if (firstPage?.offsetHeight) popover.dataset.pageRatio = String(firstPage.offsetWidth / firstPage.offsetHeight);
        const fit=()=>{
            const width=Math.max(0,...[...host.querySelectorAll('section.docx')].map(page=>page.offsetWidth))+24;
            if(width>24) {host.style.width=width+'px';host.style.zoom=String(Math.min(1,frame.contentDocument.documentElement.clientWidth/width));}
        };
        new ResizeObserver(fit).observe(frame);fit();
    }

    const closePreview = (container) => {
        if (!container) return;
        container.classList.remove("is-preview-open");
        container.querySelector(".document-apercu-trigger")?.setAttribute("aria-expanded", "false");
        delete container.dataset.apercuOuvertParClic;
        if (activeContainer === container) activeContainer = null;
    };

    const positionPreview = (trigger, popover, bridge) => {
        const margin = 12;
        const bottomGap = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
        const navbar = document.querySelector(".navigation_header");
        const topLimit = Math.max(margin, (navbar?.getBoundingClientRect().bottom || 0) + margin);
        const availableHeight = Math.max(0, window.innerHeight - topLimit - bottomGap);
        const ratio = Number(popover.dataset.pageRatio) || (210 / 297);
        const isPdf = trigger.dataset.previewType === 'pdf';
        // Réserver la barre d'outils et les marges du lecteur PDF, puis calculer
        // la largeur de la page sur la hauteur restante, sans bandes inutiles.
        const pdfChromeHeight = 90, pdfChromeWidth = 42;
        const preferredWidth = isPdf
            ? Math.max(0, availableHeight - pdfChromeHeight) * ratio + pdfChromeWidth
            : availableHeight * ratio;
        const previewWidth = Math.min(preferredWidth, window.innerWidth - 2 * margin);
        const previewHeight = isPdf ? availableHeight : Math.min(availableHeight, previewWidth / ratio);

        popover.style.width = `${previewWidth}px`;
        popover.style.height = `${previewHeight}px`;
        popover.style.maxHeight = `${availableHeight}px`;
        if (isPdf) {
            // Un point PDF vaut 96/72 pixels CSS au zoom 100 %.
            const pageHeight = Number(popover.dataset.pageHeight) || 841.89;
            const pagePixels = Math.max(1, Math.min(availableHeight - pdfChromeHeight,
                (previewWidth - pdfChromeWidth) / ratio));
            popover.dataset.pdfZoom = String(Math.max(1, Math.floor(pagePixels / (pageHeight * 96 / 72) * 100)));
        }

        const triggerRect = trigger.getBoundingClientRect();
        const popoverRect = popover.getBoundingClientRect();

        let left = triggerRect.right + margin;
        if (left + popoverRect.width > window.innerWidth - margin) {
            left = triggerRect.left - popoverRect.width - margin;
        }

        left = Math.max(margin, Math.min(left, window.innerWidth - popoverRect.width - margin));

        const top = topLimit;

        popover.style.left = `${left}px`;
        popover.style.top = `${top}px`;

        if (bridge) {
            const popoverLeft = left;
            const popoverRight = left + popoverRect.width;
            const previewIsRight = popoverLeft >= triggerRect.right;
            const bridgeLeft = previewIsRight ? triggerRect.right : popoverRight;
            const bridgeRight = previewIsRight ? popoverLeft : triggerRect.left;

            bridge.style.left = `${bridgeLeft}px`;
            bridge.style.top = `${triggerRect.top - 10}px`;
            bridge.style.width = `${Math.max(0, bridgeRight - bridgeLeft)}px`;
            bridge.style.height = `${triggerRect.height + 20}px`;
        }
    };

    const triggersInitialises = new WeakSet();

    const initialiserApercuDocument = (trigger) => {
        if (!trigger || triggersInitialises.has(trigger)) return;
        triggersInitialises.add(trigger);

        const container = trigger.closest(".document-avec-apercu");
        const popover = container?.querySelector(".document-apercu-popover");
        const bridge = container?.querySelector(".document-apercu-pont");
        const correctionButton = container?.querySelector(".remplacer-acte-toggle");
        let previewLoaded = false;
        let previewLoading = false;
        let closeTimeout = null;

        const cancelScheduledClose = () => {
            if (!closeTimeout) return;
            clearTimeout(closeTimeout);
            closeTimeout = null;
        };

        const scheduleClose = () => {
            cancelScheduledClose();
            closeTimeout = setTimeout(() => {
                const sourisDansLeScope = (
                    container.matches(":hover")
                    || bridge?.matches(":hover")
                    || popover.matches(":hover")
                );

                if (!sourisDansLeScope) closePreview(container);
            }, 250);
        };

        const loadPreview = async () => {
            if (previewLoaded || previewLoading || !popover) return;
            previewLoading=true;

            const previewUrl = trigger.dataset.previewUrl;
            const previewType = trigger.dataset.previewType;
            let previewElement;

            try {
                if(previewType === 'docx') {
                    await renderWord(previewUrl,popover);
                    positionPreview(trigger, popover, bridge);
                    previewLoaded=true;
                    return;
                }
                if (previewType === "pdf") {
                    const response = await fetch(previewUrl, {
                        credentials: "same-origin",
                        cache: "no-store"
                    });

                    if (!response.ok) throw new Error(`HTTP ${response.status}`);

                    const pdfBlob = await response.blob();
                    const ratio = Number(response.headers.get('X-Document-Aspect-Ratio'));
                    if (ratio > 0 && Number.isFinite(ratio)) popover.dataset.pageRatio = String(ratio);
                    const height = Number(response.headers.get('X-Document-Page-Height'));
                    if (height > 0 && Number.isFinite(height)) popover.dataset.pageHeight = String(height);
                    positionPreview(trigger, popover, bridge);
                    // Afficher toute la page, y compris son bas, sans défilement.
                    previewElement = document.createElement("iframe");
                    previewElement.src = URL.createObjectURL(pdfBlob) + '#zoom=' + popover.dataset.pdfZoom;
                    previewElement.title = "Aperçu PDF";
                } else {
                    previewElement = document.createElement("img");
                    // Réduire les grandes images sans agrandir les petites.
                    previewElement.style.objectFit = "scale-down";
                    previewElement.src = previewUrl;
                    previewElement.alt = "Aperçu du document";
                }

                previewElement.className = "document-apercu-contenu";
                popover.replaceChildren(previewElement);
                previewLoaded = true;
            } catch (error) {
                const message = document.createElement("span");
                message.className = "document-apercu-erreur";
                message.textContent = "L’aperçu ne peut pas être chargé.";
                popover.replaceChildren(message);
                console.error("Erreur de chargement de l’aperçu :", error);
            } finally {
                previewLoading=false;
            }
        };

        container.closest('.fiche-suivi-info')?.addEventListener('tracking-document-updated',()=>{
            previewLoaded=false;
            if(container.classList.contains('is-preview-open')) loadPreview();
        });
        const openPreview = () => {
            if (!container || !popover) return;
            cancelScheduledClose();

            if (activeContainer && activeContainer !== container) {
                closePreview(activeContainer);
            }

            activeContainer = container;
            container.classList.add("is-preview-open");
            trigger.setAttribute("aria-expanded", "true");
            if(container.closest('.fiche-suivi-info')) previewLoaded=false;
            loadPreview();
            requestAnimationFrame(() => {
                requestAnimationFrame(() => positionPreview(trigger, popover, bridge));
            });
        };

        trigger.addEventListener("click", () => {
            if (
                container.classList.contains("is-preview-open")
                && container.dataset.apercuOuvertParClic === "true"
            ) {
                closePreview(container);
                return;
            }

            container.dataset.apercuOuvertParClic = "true";
            openPreview();
        });

        const closeFromCorrection = () => {
            closePreview(container);
        };
        correctionButton?.addEventListener("mouseenter", closeFromCorrection);
        correctionButton?.addEventListener("focus", closeFromCorrection);

        container.addEventListener("mouseenter", cancelScheduledClose);
        container.addEventListener("mouseleave", scheduleClose);
        bridge?.addEventListener("mouseenter", cancelScheduledClose);
        bridge?.addEventListener("mouseleave", scheduleClose);
        popover.addEventListener("mouseenter", cancelScheduledClose);
        popover.addEventListener("mouseleave", scheduleClose);
        container.addEventListener("focusout", (event) => {
            if (!container.contains(event.relatedTarget)) scheduleClose();
        });
    };

    window.initialiserApercuDocument = initialiserApercuDocument;
    window.fermerApercuDocument = () => closePreview(activeContainer);
    document.querySelectorAll(".document-apercu-trigger").forEach(initialiserApercuDocument);

    window.addEventListener("resize", () => {
        if (!activeContainer) return;
        const trigger = activeContainer.querySelector(".document-apercu-trigger");
        const popover = activeContainer.querySelector(".document-apercu-popover");
        const bridge = activeContainer.querySelector(".document-apercu-pont");
        if (trigger && popover) positionPreview(trigger, popover, bridge);
    });

    window.addEventListener("scroll", () => {
        if (!activeContainer) return;
        const trigger = activeContainer.querySelector(".document-apercu-trigger");
        const popover = activeContainer.querySelector(".document-apercu-popover");
        const bridge = activeContainer.querySelector(".document-apercu-pont");
        if (trigger && popover) positionPreview(trigger, popover, bridge);
    }, { passive: true });

    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") closePreview(activeContainer);
    });
});
