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
    async function wordPreviewContent(blob, editable = [], signatures = []) {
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
                const props=[...control.children].find(child=>child.namespaceURI===ns && child.localName==='sdtPr');
                const id=props?.getElementsByTagNameNS(ns,'id')[0]?.getAttributeNS(ns,'val');
                const item=editable.find(item=>item.key===`${part.name}#${id}`);
                const tag=props?.getElementsByTagNameNS(ns,'tag')[0]?.getAttributeNS(ns,'val');
                const signature=signatures.find(item=>tag===`signature.${item.role}`);
                const placeholder=props?.getElementsByTagNameNS(ns,'showingPlcHdr')[0];
                if(signature && content && placeholder && !['false','0','off'].includes(placeholder.getAttributeNS(ns,'val'))){
                    const target=content.getElementsByTagNameNS(ns,'p')[0] || content;
                    const marker=value=>{const run=xml.createElementNS(ns,'w:r'),text=xml.createElementNS(ns,'w:t');text.textContent=value;run.append(text);return run;};
                    target.insertBefore(marker(signature.start),target.firstChild);
                    target.append(marker(signature.end));signature.empty=true;
                }
                const texts=content ? [...content.getElementsByTagNameNS(ns,'t')] : [];
                if(item)item.empty=Boolean(placeholder && !['false','0','off'].includes(placeholder.getAttributeNS(ns,'val'))) || !texts.some(text=>text.textContent.trim());
                if(item && content && !texts.length) {
                    let paragraph=content.getElementsByTagNameNS(ns,'p')[0];
                    const inline=control.parentElement?.localName==='p';
                    if(!paragraph && !inline) {paragraph=xml.createElementNS(ns,'w:p');content.append(paragraph);}
                    const run=xml.createElementNS(ns,'w:r'),text=xml.createElementNS(ns,'w:t');
                    run.append(text);(paragraph || content).append(run);texts.push(text);
                }
                if(item && texts.length) {
                    texts[0].textContent=item.start+texts[0].textContent;
                    texts[texts.length-1].textContent+=item.end;
                }
                if(content) {control.replaceWith(...content.childNodes);changed=true;}
            }
            if(controls.length) zip.file(part.name,new XMLSerializer().serializeToString(xml));
        }
        return changed ? zip.generateAsync({type:'blob'}) : blob;
    }
    async function renderWord(url,popover,snapshot=null,hiddenUntilReady=false) {
        await loadWordLibraries();
        let blob;
        if(snapshot) blob=new Blob([Uint8Array.from(atob(snapshot.docx),c=>c.charCodeAt(0))]);
        else {
            const response=await fetch(url,{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(20000)});
            if(!response.ok) throw new Error(`HTTP ${response.status}`);
            blob=await response.blob();
        }
        const nonce=crypto.randomUUID().replaceAll('-','');
        const block=popover.closest('.fiche-suivi-info');
        const readonlyControls=JSON.parse(block?.querySelector('#tracking-preview-labels')?.textContent || '[]') || [];
        const editable=(snapshot?.controls || readonlyControls.filter(item=>item.type!=='IMAGE')).map((item,i)=>({...item,start:`AGIDASTART${nonce}X${i}END`,end:`AGIDAEND${nonce}X${i}END`}));
        const signatures=(block?.dataset.trackingSignatureRoles || '').trim().split(/\s+/).filter(role=>['instructeur','valideur'].includes(role))
            .map((role,i)=>({role,required:readonlyControls.some(item=>item.tag===`signature.${role}` && item.required),start:`AGIDASIGNSTART${nonce}X${i}END`,end:`AGIDASIGNEND${nonce}X${i}END`}));
        const frame=document.createElement('iframe');frame.className='document-apercu-contenu';frame.title='Aperçu Word';
        if(hiddenUntilReady)frame.style.visibility='hidden';
        frame.setAttribute('sandbox','allow-same-origin');
        const ready=new Promise(resolve=>frame.addEventListener('load',resolve,{once:true}));
        frame.srcdoc=`<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data: blob:; font-src data: blob:; style-src 'unsafe-inline'"><style>body{margin:0;background:#edf0ee} .docx-wrapper{padding:12px!important}</style></head><body><div id="word"></div></body></html>`;
        if(hiddenUntilReady){
            // Garder le document affiché pendant la construction de son remplaçant.
            // Une actualisation automatique peut survenir juste après l’ouverture.
            frame.style.position='absolute';frame.style.left='0';frame.style.top='0';
            popover.append(frame);
        }else popover.replaceChildren(frame);
        await ready;
        const host=frame.contentDocument.getElementById('word');
        await window.docx.renderAsync(await wordPreviewContent(blob,editable,signatures),host,null,{useBase64URL:true,renderAltChunks:false,ignoreLastRenderedPageBreak:false});
        if(block){
            const pageStyle=frame.contentDocument.createElement('style');
            pageStyle.textContent='body{background:white}.docx-wrapper{background:white!important;padding-top:0!important;border-top:1px solid #000}.docx-wrapper>section.docx{box-shadow:none!important}';
            frame.contentDocument.head.append(pageStyle);
        }
        for(const signature of signatures.filter(item=>item.empty)){
            const doc=frame.contentDocument;
            const locate=token=>{const walker=doc.createTreeWalker(host,NodeFilter.SHOW_TEXT);while(walker.nextNode()){const index=walker.currentNode.textContent.indexOf(token);if(index>=0)return {node:walker.currentNode,index};}};
            const start=locate(signature.start),end=locate(signature.end);if(!start || !end)continue;
            const range=doc.createRange();range.setStart(start.node,start.index);range.setEnd(end.node,end.index+signature.end.length);
            const wrapper=doc.createElement('span');wrapper.dataset.signatureRole=signature.role;
            wrapper.style.cssText='position:relative;display:inline-block;max-width:100%;vertical-align:middle';
            if(signature.required){wrapper.style.outline='1px dashed #c49544';wrapper.style.background='#fff3dd';}
            wrapper.append(range.extractContents());range.insertNode(wrapper);
            // Conserver les dimensions du cadre Word, masquer uniquement son image indicative.
            wrapper.querySelectorAll('img,svg,canvas').forEach(image=>{image.style.visibility='hidden';});
            wrapper.style.minWidth='110px';wrapper.style.minHeight='36px';
            const walker=doc.createTreeWalker(wrapper,NodeFilter.SHOW_TEXT);
            while(walker.nextNode())walker.currentNode.textContent=walker.currentNode.textContent.replace(signature.start,'').replace(signature.end,'');
            const action=doc.createElement('span');action.dataset.signatureAction='';
            action.style.cssText='position:absolute;inset:0;display:flex;align-items:center;justify-content:center;gap:4px';
            const button=(label,fn)=>{const b=doc.createElement('button');b.type='button';b.textContent=label;b.style.cssText='border:1px solid #89a78b;border-radius:4px;background:#f5faf1;color:#245a31;padding:4px 8px;cursor:pointer;font:12px Arial,sans-serif;line-height:1.2';if(label==='Signer'){b.style.background='#fff0e5';b.style.borderColor='#dca17e';b.style.color='#a34426';}if(label==='Annuler'){b.style.background='#fff0ed';b.style.borderColor='#e3b4ad';b.style.color='#9b4138';}b.addEventListener('click',event=>{event.preventDefault();event.stopPropagation();fn();});return b;};
            const initial=()=>action.replaceChildren(button('Signer',()=>{
                action.replaceChildren(button('Valider',()=>block.dispatchEvent(new CustomEvent('tracking-sign-request',{bubbles:true,detail:{role:signature.role}}))),button('Annuler',initial));
            }));
            initial();wrapper.append(action);
        }
        if(popover.closest('.fiche-suivi-info')) {
            const tableStyle=frame.contentDocument.createElement('style');
            tableStyle.textContent='#word table{table-layout:fixed}#word td,#word th{overflow-wrap:anywhere;word-break:normal;min-width:0}#word td p,#word td span,#word th p,#word th span{overflow-wrap:anywhere}';
            frame.contentDocument.head.append(tableStyle);
            // Un léger retrait intérieur évite que le surlignage SDT touche la bordure.
            for(const cell of host.querySelectorAll('td,th')) {
                const computed=frame.contentWindow.getComputedStyle(cell);
                cell.style.paddingTop=Math.max(4,parseFloat(computed.paddingTop) || 0)+'px';
                cell.style.paddingBottom=Math.max(4,parseFloat(computed.paddingBottom) || 0)+'px';
            }
            // Le crénage de certaines polices est mal restitué dans les cellules tournées.
            for(const paragraph of host.querySelectorAll('td p,th p')) {
                if(paragraph.textContent.trim()!=='VALIDEUR') continue;
                for(const element of [paragraph,...paragraph.querySelectorAll('span')]) {
                    element.style.fontKerning='none';
                    element.style.fontVariantLigatures='none';
                    element.style.letterSpacing='.03em';
                    element.style.whiteSpace='nowrap';
                }
            }
        }
        if(editable.length) {
            const doc=frame.contentDocument;
            const locate=token=>{
                const walker=doc.createTreeWalker(host,NodeFilter.SHOW_TEXT);
                while(walker.nextNode()) { const index=walker.currentNode.textContent.indexOf(token); if(index>=0) return {node:walker.currentNode,index}; }
            };
            for(const item of editable) {
                // Les en-têtes peuvent être répétés visuellement sur plusieurs pages.
                while(locate(item.start) && locate(item.end)) {
                const start=locate(item.start),end=locate(item.end);
                const range=doc.createRange();range.setStart(start.node,start.index);range.setEnd(end.node,end.index+item.end.length);
                const control=doc.createElement('span');
                if(snapshot)control.dataset.trackingControl=item.key;
                control.title=item.label;
                const typography=frame.contentWindow.getComputedStyle(start.node.parentElement);
                control.style.fontSize=typography.fontSize;
                control.style.fontFamily=typography.fontFamily;
                control.style.color=typography.color;
                control.append(range.extractContents());range.insertNode(control);
                const walker=doc.createTreeWalker(control,NodeFilter.SHOW_TEXT);
                while(walker.nextNode()) walker.currentNode.textContent=walker.currentNode.textContent.replace(item.start,'').replace(item.end,'');
                if(!snapshot){
                    if(item.required && item.empty){control.classList.add('tracking-required-empty');control.textContent=control.textContent.replace(/\s+/g,' ').trim();}
                    continue;
                }
                if(!item.value.trim()) control.textContent=(item.placeholder || '').replace(/\s+/g,' ').trim();
                control.tabIndex=0; control.setAttribute('role','button');control.title=item.label;
                control.classList.toggle('is-empty',!item.value.trim());
                if(item.required)control.dataset.required='true';
                if(!item.value.trim() && ['libre.description_enjeux','libre.description_mesures'].includes(item.tag)){
                    control.dataset.expandedEmpty='true';
                }
                }
            }
            const style=doc.createElement('style');style.textContent='[data-tracking-control]{display:inline-block;box-sizing:border-box;max-width:100%;vertical-align:text-top;line-height:normal;background:transparent;border:1px dashed transparent;padding:1px 3px;cursor:pointer;border-radius:2px;overflow-wrap:anywhere;white-space:pre-wrap;word-break:normal}[data-tracking-control] span{white-space:pre-wrap!important;overflow-wrap:anywhere}[data-tracking-control]:focus-visible{outline:2px solid #006131;outline-offset:-2px}[data-tracking-control].is-changed{background:#fff0bd}[data-tracking-control].is-empty{background:transparent;border-color:transparent;min-width:min(10.5em,100%);min-height:1.5em;padding:2px 4px;white-space:nowrap;overflow:clip}[data-tracking-control]:hover,[data-tracking-control]:focus-visible,[data-tracking-control].is-changed{background:#e8f1d9;border-color:#7e9c60}[data-tracking-control].is-empty:hover,[data-tracking-control].is-empty:focus-visible{background:#fff3dd;border-color:#c49544}[data-tracking-control].is-empty:empty::before{content:"\\00a0";visibility:hidden}';style.textContent+='[data-tracking-control].is-empty[data-required="true"],.tracking-required-empty{display:inline-block;box-sizing:border-box;max-width:100%;vertical-align:text-top;background:#fff3dd;border:1px dashed #c49544;border-radius:2px;min-width:min(10.5em,100%);min-height:1.5em;padding:2px 4px;line-height:normal;white-space:nowrap;overflow:clip}.tracking-required-empty:empty::before{content:"\\00a0";visibility:hidden}';doc.head.append(style);
        }
        // Agrandir dans la place existante, sans pousser les bordures du tableau.
        for(const control of host.querySelectorAll('[data-expanded-empty]')){
            const cell=control.closest('td');if(!cell)continue;
            const cellBox=cell.getBoundingClientRect(),box=control.getBoundingClientRect();
            const scale=cellBox.height/(cell.offsetHeight || cellBox.height) || 1;
            const available=Math.max(0,(cellBox.bottom-box.top)/scale-4);
            const font=parseFloat(frame.contentWindow.getComputedStyle(control).fontSize) || 12;
            Object.assign(control.style,{width:'min(21em,100%)',minWidth:'0',minHeight:'0',height:Math.min(font*2.4+6,available)+'px',whiteSpace:'normal',lineHeight:'1.2'});
        }
        // Garder les libellés courts du modèle sur une ligne, même répartis entre runs.
        for(const paragraph of host.querySelectorAll('p')) {
            const label=/(?:Date\s+limite\s+d[’']instruction|Description\s+des\s+mesures\s+prises\s+pour\s+réduire\s+l[’']impact)\s*:?/i.exec(paragraph.textContent);
            if(!label) continue;
            const nodes=frame.contentDocument.createTreeWalker(paragraph,NodeFilter.SHOW_TEXT);
            let offset=0;
            while(nodes.nextNode()) {
                const text=nodes.currentNode, start=offset;offset+=text.textContent.length;
                text.textContent=[...text.textContent].map((char,index)=>
                    start+index>=label.index && start+index<label.index+label[0].length && /\s/.test(char) ? '\u00a0' : char).join('');
            }
            if(/^Description/i.test(label[0])) {
                const range=frame.contentDocument.createRange();
                const texts=frame.contentDocument.createTreeWalker(paragraph,NodeFilter.SHOW_TEXT);
                let position=0,started=false;
                while(texts.nextNode()) {
                    const node=texts.currentNode,end=position+node.textContent.length;
                    if(!started && end>label.index) {range.setStart(node,label.index-position);started=true;}
                    if(started && end>=label.index+label[0].length) {range.setEnd(node,label.index+label[0].length-position);break;}
                    position=end;
                }
                const box=frame.contentDocument.createElement('span');box.dataset.previewSingleLine='';
                box.style.cssText='display:inline-block;white-space:nowrap;overflow-wrap:normal;word-break:normal';
                box.append(range.extractContents());range.insertNode(box);
                for(const element of [box,...box.querySelectorAll('*')]) {
                    element.style.setProperty('white-space','nowrap','important');
                    element.style.setProperty('overflow-wrap','normal','important');
                    element.style.setProperty('word-break','normal','important');
                }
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
                path.style.cssText='display:inline-block;max-width:100%;overflow-wrap:anywhere;word-break:normal;vertical-align:text-top';
                path.style.font=frame.contentWindow.getComputedStyle(text.parentElement).font;
                fragment.append(path);offset=match.index+match[0].length;
            }
            fragment.append(text.textContent.slice(offset));text.replaceWith(fragment);
        }
        await frame.contentDocument.fonts.ready;
        // Réduire uniquement ce libellé si les métriques HTML sont plus larges que celles de Word.
        for(const label of host.querySelectorAll('[data-preview-single-line]')) {
            const paragraph=label.closest('p'),width=label.getBoundingClientRect().width;
            const available=paragraph.clientWidth;
            if(width>available && available>0) {
                const ratio=(available-1)/width;
                const sizes=[label,...label.querySelectorAll('span')].map(element=>[element,parseFloat(frame.contentWindow.getComputedStyle(element).fontSize)]);
                for(const [element,size] of sizes) element.style.fontSize=(size*ratio)+'px';
            }
        }
        if(popover.closest('.fiche-suivi-info')) {
            await Promise.all([...frame.contentDocument.images].map(image=>image.decode().catch(()=>{})));
            for(const article of host.querySelectorAll('section.docx article')) {
                const table=article.querySelector('table'),image=article.querySelector('img,svg');
                if(!table || !image || table.contains(image) || !(image.compareDocumentPosition(table)&Node.DOCUMENT_POSITION_FOLLOWING)) continue;
                const scale=article.offsetWidth ? article.getBoundingClientRect().width/article.offsetWidth : 1;
                const gap=(table.getBoundingClientRect().top-image.getBoundingClientRect().bottom)/(scale || 1);
                if(gap>6) {
                    const margin=parseFloat(frame.contentWindow.getComputedStyle(table).marginTop) || 0;
                    table.style.marginTop=(margin-(gap-6))+'px';
                }
            }
        }
        const firstPage = host.querySelector('section.docx');
        if (firstPage?.offsetHeight) popover.dataset.pageRatio = String(firstPage.offsetWidth / firstPage.offsetHeight);
        const fit=()=>{
            const width=Math.max(0,...[...host.querySelectorAll('section.docx')].map(page=>page.offsetWidth))+24;
            // Garder une base stable même quand le zoom fait apparaître une barre de défilement.
            if(width>24) {
                host.style.width=width+'px';host.style.zoom=String(Math.min(1,Math.max(1,frame.clientWidth-16)/width)*(Number(frame.dataset.previewZoom)||1));
                const scroller=frame.contentDocument.scrollingElement;
                scroller.scrollLeft=Math.max(0,(scroller.scrollWidth-scroller.clientWidth)/2);
            }
        };
        frame.addEventListener('tracking-preview-zoom',fit);
        new ResizeObserver(fit).observe(frame);fit();
        return frame;
    }

    const closePreview = async (container) => {
        if (!container) return;
        if(container.trackingEditor) {
            const allowed=container.trackingEditor.canClose();
            if(!(allowed instanceof Promise ? await allowed : allowed)) return;
        }
        container.trackingEditor?.destroy();container.trackingEditor=null;
        container.classList.remove("is-preview-open");
        container.querySelector(".document-apercu-trigger")?.setAttribute("aria-expanded", "false");
        delete container.dataset.apercuOuvertParClic;
        if (activeContainer === container) activeContainer = null;
    };

    const positionPreview = (trigger, popover, bridge) => {
        const margin = 12;
        const bottomGap = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
        const navbar = document.querySelector(".navigation_header");
        const topLimit = trigger.closest('.fiche-suivi-info') ? bottomGap
            : Math.max(margin, (navbar?.getBoundingClientRect().bottom || 0) + margin);
        const availableHeight = Math.max(0, window.innerHeight - topLimit - bottomGap);
        const ratio = Number(popover.dataset.pageRatio) || (210 / 297);
        const isPdf = trigger.dataset.previewType === 'pdf';
        // Réserver la barre d'outils et les marges du lecteur PDF, puis calculer
        // la largeur de la page sur la hauteur restante, sans bandes inutiles.
        const pdfChromeHeight = 90, pdfChromeWidth = 42;
        const preferredWidth = isPdf
            ? Math.max(0, availableHeight - pdfChromeHeight) * ratio + pdfChromeWidth
            : availableHeight * ratio;
        const compact=Boolean(trigger.closest('.fiche-suivi-info') && (window.innerWidth<=1536 || window.innerHeight<=850));
        const previewWidth = compact ? Math.min(860,window.innerWidth-2*margin) : Math.min(preferredWidth, window.innerWidth - 2 * margin);
        const previewHeight = (isPdf || compact) ? availableHeight : Math.min(availableHeight, previewWidth / ratio);

        popover.style.width = `${previewWidth}px`;
        popover.style.height = `${previewHeight}px`;
        popover.style.maxHeight = `${availableHeight}px`;
        if (isPdf) {
            // Un point PDF vaut 96/72 pixels CSS au zoom 100 %.
            const pageHeight = Number(popover.dataset.pageHeight) || 841.89;
            const pagePixels = Math.max(1, compact ? (previewWidth-pdfChromeWidth)/ratio
                : Math.min(availableHeight - pdfChromeHeight,(previewWidth - pdfChromeWidth) / ratio));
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
        const persistent=Boolean(container?.closest('.fiche-suivi-info') && trigger.dataset.previewType==='docx');
        let previewLoaded = false;
        let previewLoading = false;
        let savedView = null;
        let resetView = false;
        let closeTimeout = null;

        const cancelScheduledClose = () => {
            if (!closeTimeout) return;
            clearTimeout(closeTimeout);
            closeTimeout = null;
        };

        const scheduleClose = () => {
            if(persistent) return;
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
            const previousFrame=popover.querySelector('iframe.document-apercu-contenu');
            const previousScroll=previousFrame?.contentDocument?.scrollingElement;
            const view=resetView ? null : previousScroll?{top:previousScroll.scrollTop,left:previousScroll.scrollLeft,zoom:previousFrame.dataset.previewZoom}:savedView;
            resetView=false;
            if(view)savedView=view;
            previewLoading=true;
            let openingOverlay;
            if(persistent && trigger.dataset.previewType==='docx' && popover.style.visibility==='hidden'){
                openingOverlay=document.createElement('div');openingOverlay.setAttribute('role','status');
                openingOverlay.style.cssText='position:fixed;inset:0;z-index:2147483646;background:#ffffffb8;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:12px;cursor:wait';
                const gif=document.createElement('img');gif.src=container.closest('.fiche-suivi-info').dataset.trackingLoadingUrl;
                gif.width=48;gif.height=48;gif.alt='';
                const label=document.createElement('span');label.textContent='Ouverture de la fiche de suivi…';
                openingOverlay.append(gif,label);document.body.append(openingOverlay);
            }
            popover.querySelector('.document-apercu-erreur')?.remove();

            const previewUrl = trigger.dataset.previewUrl;
            const previewType = trigger.dataset.previewType;
            let previewElement;

            try {
                if(previewType === 'docx') {
                    let initialSnapshot=null,initialError='';
                    const trackingBlock=container.closest('.fiche-suivi-info');
                    if(persistent && trackingBlock?.dataset.trackingCanEdit==='true'){
                        const deadline=Date.now()+60000;
                        while(true){
                            try{
                                const response=await fetch(trackingBlock.dataset.trackingEditUrl,{method:'POST',credentials:'same-origin',cache:'no-store',
                                    headers:{'Content-Type':'application/json','X-CSRFToken':document.querySelector('[name=csrfmiddlewaretoken]')?.value || ''},
                                    body:JSON.stringify({action:'open'}),signal:AbortSignal.timeout(60000)});
                                const result=await response.json();
                                if(!response.ok){
                                    if(result.code==='tracking_busy' && Date.now()<deadline){await new Promise(resolve=>setTimeout(resolve,1000));continue;}
                                    throw Error(result.error || 'Document indisponible.');
                                }
                                initialSnapshot=result;break;
                            }catch(error){initialError=error.message;break;}
                        }
                    }
                    // docx-preview peuple le DOM progressivement : ne pas exposer ce rendu intermédiaire.
                    let frame=await renderWord(previewUrl,popover,initialSnapshot,persistent || Boolean(view));
                    if(view?.zoom)frame.dataset.previewZoom=view.zoom;
                    if(persistent) {
                        if(!window.createTrackingDocxEditor) await loadScript(new URL('tracking_docx_editor.js?v=23',script.src).href);
                        popover.querySelectorAll('.tracking-editor-toolbar,.tracking-editor-status').forEach(element=>element.remove());
                        container.trackingEditor=window.createTrackingDocxEditor({container,popover,frame,
                            render:snapshot=>renderWord(previewUrl,popover,snapshot),close:()=>closePreview(container),initialSnapshot,initialError});
                    }
                    await container.trackingEditor?.ready;
                    positionPreview(trigger, popover, bridge);
                    await frame.contentDocument.fonts.ready;
                    await Promise.all([...frame.contentDocument.images].map(image=>image.decode().catch(()=>{})));
                    await new Promise(resolve=>{requestAnimationFrame(()=>requestAnimationFrame(resolve));setTimeout(resolve,80);});
                    frame.dispatchEvent(new Event('tracking-preview-zoom'));
                    if(view){
                        await new Promise(resolve=>{requestAnimationFrame(()=>requestAnimationFrame(resolve));setTimeout(resolve,50);});
                        frame.contentDocument.scrollingElement.scrollTop=view.top;
                        frame.contentDocument.scrollingElement.scrollLeft=view.left;
                    }
                    // Échanger les deux rendus dans la même tâche, sans image blanche intermédiaire.
                    const toolbar=popover.querySelector('.tracking-editor-toolbar');
                    const status=popover.querySelector('.tracking-editor-status');
                    for(const child of [...popover.children])if(![frame,toolbar,status].includes(child))child.remove();
                    frame.style.position='';frame.style.left='';frame.style.top='';
                    frame.dispatchEvent(new Event('tracking-preview-zoom'));
                    if(view){frame.contentDocument.scrollingElement.scrollTop=view.top;frame.contentDocument.scrollingElement.scrollLeft=view.left;}
                    frame.style.visibility='visible';
                    popover.style.visibility='visible';
                    const remember=()=>{const scroll=frame.contentDocument?.scrollingElement;if(scroll)savedView={top:scroll.scrollTop,left:scroll.scrollLeft,zoom:frame.dataset.previewZoom};};
                    frame.contentDocument.addEventListener('scroll',remember,{passive:true});remember();
                    const signStatus=container.closest('.fiche-suivi-info')?.querySelector('[data-tracking-sign-status]');
                    if(signStatus)signStatus.textContent='';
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
                if(persistent){
                    container.trackingEditor?.destroy();container.trackingEditor=null;
                    const close=document.createElement('button');close.type='button';close.textContent='×';
                    close.setAttribute('aria-label','Fermer l’aperçu');close.title='Fermer l’aperçu';
                    close.style.cssText='position:absolute;top:8px;right:8px;width:26px;height:26px;border:1px solid #becabd;border-radius:5px;background:white;color:#263d2a;cursor:pointer;font-size:18px';
                    close.addEventListener('click',event=>{event.stopPropagation();closePreview(container);});
                    popover.append(close);
                }
                console.error("Erreur de chargement de l’aperçu :", error);
            } finally {
                openingOverlay?.remove();
                popover.style.visibility='visible';
                previewLoading=false;
            }
        };

        container.closest('.fiche-suivi-info')?.addEventListener('tracking-document-updated',event=>{
            previewLoaded=false;
            if(container.trackingEditor?.editing) return;
            container.trackingEditor?.destroy();container.trackingEditor=null;
            if(container.classList.contains('is-preview-open')) {
                const ready=loadPreview();
                if(event.detail)event.detail.ready=ready;
            }
        });
        const openPreview = () => {
            if (!container || !popover) return;
            cancelScheduledClose();
            const signStatus=container.closest('.fiche-suivi-info')?.querySelector('[data-tracking-sign-status]');
            if(signStatus)signStatus.textContent='';

            if (activeContainer && activeContainer !== container) {
                closePreview(activeContainer);
                if(activeContainer && activeContainer !== container) return;
            }

            activeContainer = container;
            resetView=true;savedView=null;
            // Une réouverture ne doit pas montrer l’ancien iframe avant de le remplacer.
            if(persistent && !container.classList.contains('is-preview-open'))popover.style.visibility='hidden';
            container.classList.add("is-preview-open");
            trigger.setAttribute("aria-expanded", "true");
            if(container.closest('.fiche-suivi-info') && !container.trackingEditor) previewLoaded=false;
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
