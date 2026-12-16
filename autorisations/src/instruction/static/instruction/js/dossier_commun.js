// Regroupe le code JS mutualisable pour preinstruction_dossier.html et instruction_dosier.html
document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('.formulaire-manif-orphelin-reception').forEach(form => {
        const title=form.querySelector('.dossier-form-header > h1');
        const menu=form.querySelector('.dossier-actions-menu');
        if(!title || !menu)return;
        const align=()=>{
            // Réserver la hauteur réelle du menu, y compris si ses libellés se replient.
            const space=Math.max(0,menu.getBoundingClientRect().bottom-title.getBoundingClientRect().top+12);
            title.style.paddingTop=space+'px';
        };
        new ResizeObserver(align).observe(menu);
        window.addEventListener('resize',align);
        align();
    });
});
document.addEventListener('DOMContentLoaded', () => {
    let fiche = document.querySelector('[data-tracking-refresh-url]');
    if (!fiche) return;
    let stopped = false;
    let timer;
    let availability='available';
    let version;
    const schedule = () => {
        if (!stopped) timer = window.setTimeout(check, fiche.hasAttribute('data-tracking-pending') ? 2000 : 60000);
    };
    const check = async () => {
        if (document.hidden) { schedule(); return; }
        try {
            const pending = fiche.hasAttribute('data-tracking-pending');
            const url = new URL(fiche.dataset.trackingRefreshUrl, window.location.href);
            url.searchParams.set('block', '1');
            const response = await fetch(url, {
                credentials: 'same-origin', headers: {'X-Requested-With': 'XMLHttpRequest'},
                signal: AbortSignal.timeout(20000)
            });
            if (!response.ok || response.redirected) { stopped = true; return; }
            const state = await response.json();
            if(fiche.dataset.signing) return;
            // Une actualisation du bloc ne doit jamais effacer les saisies de l'éditeur.
            if ([...fiche.querySelectorAll('.document-avec-apercu')].some(item=>item.trackingEditor?.editing)) return;
            if(state.availability==='available'){
                const status=fiche.querySelector('[data-tracking-sign-status]');if(status)status.textContent='';
            }
            if (state.html && (!pending || !state.pending) && (pending || availability!==state.availability)) {
                const host = document.createElement('div');
                host.innerHTML = state.html;
                const next = host.querySelector('.fiche-suivi-info');
                if (next) {
                    fiche.replaceWith(next);
                    fiche = next;
                    next.querySelectorAll('.document-apercu-trigger').forEach(trigger => window.initialiserApercuDocument?.(trigger));
                }
            }
            if(version!==undefined && version!==state.version) fiche.dispatchEvent(new CustomEvent('tracking-document-updated',{bubbles:true}));
            version=state.version;
            availability=state.availability;
            if (!state.active_docx && !state.pending) stopped = true;
        } catch (error) {
            // Incident temporaire : nouvelle tentative sans recharger la page.
        } finally { schedule(); }
    };
    check();
    window.addEventListener('pagehide', () => { stopped = true; window.clearTimeout(timer); }, {once: true});
});

document.addEventListener('submit',async event=>{
    const form=event.target.closest?.('[data-tracking-recreate]');
    if(!form) return;
    event.preventDefault();
    if(!confirm('Recréer la fiche depuis les données AGIDA actuelles ? Les modifications manuelles du document disparu ne seront pas reprises.')) return;
    const button=form.querySelector('button');button.disabled=true;
    const overlay=document.getElementById('envoi-acte-attente');
    const title=document.getElementById('attente-action-titre');
    const detail=document.getElementById('attente-action-detail');
    if(title) title.textContent='Recréation de la fiche de suivi en cours…';
    if(detail) detail.textContent='Préparation de la fiche depuis les données AGIDA actuelles.';
    if(overlay) overlay.hidden=false;
    try {
        const response=await fetch(form.action,{method:'POST',body:new FormData(form),credentials:'same-origin'});
        const result=await response.json();
        if(!response.ok) throw Error(result.erreur || 'Recréation impossible.');
        window.location.reload();
    } catch(error) {if(overlay) overlay.hidden=true;alert(error.message);button.disabled=false;}
});

// Charger le remplacement de PDF avec le même indicateur que les changements d'étape.
document.addEventListener('submit', event => {
    const form = event.target;
    if (form.id !== 'fiche-suivi-remplacement' || event.defaultPrevented) return;
    const overlay = document.getElementById('envoi-acte-attente');
    const title = document.getElementById('attente-action-titre');
    const detail = document.getElementById('attente-action-detail');
    if (title) title.textContent = 'Remplacement de la fiche de suivi en cours…';
    if (detail) detail.textContent = 'Déplacement du précédent PDF dans Work et enregistrement de la nouvelle version.';
    if (overlay) overlay.hidden = false;
    const button = form.querySelector('button[type="submit"]');
    if (button) button.disabled = true;
});

// ---------------------------------------------------------------------------
// --------------------- Menu déroulant Etape dossier ------------------------
// ---------------------------------------------------------------------------
document.addEventListener("DOMContentLoaded", function () {
    const stateContainer = document.querySelector(".etat-badge-container");
    const dossierForm = stateContainer?.closest(".formulaire");
    if (dossierForm) {
        // Les zones fermées restent invisibles ; la zone ouverte précède ainsi
        // toujours les blocs de préparation, de documents et d'identité.
        const zones = [...dossierForm.querySelectorAll(".zone-complement")]
            .filter(zone => !zone.parentElement.closest(".zone-complement"));
        stateContainer.after(...zones);
    }
    const toggleBtn = document.getElementById("etapeMenuToggle");
    const menuContent = document.getElementById("etapeMenuContent");

    if (!toggleBtn || !menuContent) return;

    const dropdownWrapper = toggleBtn.closest(".etat-badge-menu-dropdown");
    if (!dropdownWrapper) return;

    initialiserMenuArchivage(menuContent);
    
    toggleBtn.addEventListener("click", function (e) {
        e.stopPropagation();

        const isOpen = !dropdownWrapper.classList.contains("open");

        if (isOpen) {
            menuContent.classList.add("show");
            dropdownWrapper.classList.add("open");

            ajusterHauteurMenuEtape();
        } else {
            fermerMenuEtape();
        }
    });

    document.addEventListener("click", function (e) {
        if (!dropdownWrapper.contains(e.target)) {
            fermerMenuEtape();
        }
    });
});

function ajusterHauteurMenuEtape() {
    const menu = document.getElementById("etapeMenuContent");
    const wrapper = menu?.closest(".etat-badge-menu-dropdown");
    if (!wrapper?.classList.contains("open")) return;
    // Le panneau latéral ne doit pas augmenter l'espace réservé sous le menu.
    const hauteur = menu.querySelector(".etape-archives") ? menu.offsetHeight : menu.scrollHeight;
    wrapper.style.marginBottom = `${hauteur}px`;
}

function fermerSousMenuArchivage() {
    const groupe = document.querySelector("#etapeMenuContent .etape-archives");
    if (!groupe) return;
    groupe.querySelector(".etape-archives-panel").hidden = true;
    groupe.querySelector(".etape-archives-trigger").setAttribute("aria-expanded", "false");
    groupe.classList.remove("ouvre-gauche", "ouvre-dessous");
    ajusterHauteurMenuEtape();
}

function initialiserMenuArchivage(menu) {
    if (!menu.hasAttribute("data-archivage-dn")) return;
    const actions = [...menu.children].filter(element => element.hasAttribute("data-archive-action"));
    if (actions.length < 2) return;

    const groupe = document.createElement("div");
    groupe.className = "etape-archives";
    const bouton = document.createElement("button");
    bouton.type = "button";
    bouton.className = "btn_dropdown_instruction etape-archives-trigger";
    bouton.setAttribute("aria-expanded", "false");
    bouton.setAttribute("aria-controls", "etape-archives-panel");
    const fleche = document.createElement("span");
    fleche.className = "etape-archives-arrow";
    fleche.setAttribute("aria-hidden", "true");
    fleche.textContent = "›";
    bouton.append("Archiver", fleche);
    const panneau = document.createElement("div");
    panneau.id = "etape-archives-panel";
    panneau.className = "etape-archives-panel";
    panneau.hidden = true;
    groupe.append(bouton, panneau);
    menu.insertBefore(groupe, actions[0]);

    // Déplacer les vrais boutons/formulaires conserve leurs handlers et champs.
    const ordre = ["annule", "refuse", "accepte", "non_soumis"];
    actions.sort((a, b) => ordre.indexOf(a.dataset.archiveAction) - ordre.indexOf(b.dataset.archiveAction));
    panneau.append(...actions);

    const petitEcran = window.matchMedia("(max-width: 760px)");
    const survolDisponible = window.matchMedia("(hover: hover) and (pointer: fine)");
    function positionnerPanneau() {
        groupe.classList.remove("ouvre-gauche", "ouvre-dessous");
        if (petitEcran.matches) {
            groupe.classList.add("ouvre-dessous");
        } else {
            const largeur = panneau.getBoundingClientRect().width;
            const ancre = groupe.getBoundingClientRect();
            const placeDroite = document.documentElement.clientWidth - ancre.right - 8;
            const placeGauche = ancre.left - 8;
            if (largeur > placeDroite) {
                groupe.classList.add(largeur <= placeGauche ? "ouvre-gauche" : "ouvre-dessous");
            }
        }
        ajusterHauteurMenuEtape();
    }
    function ouvrir() {
        panneau.hidden = false;
        bouton.setAttribute("aria-expanded", "true");
        positionnerPanneau();
    }
    bouton.addEventListener("click", event => {
        event.stopPropagation();
        if (panneau.hidden) ouvrir();
        else fermerSousMenuArchivage();
    });
    groupe.addEventListener("pointerenter", event => {
        if (event.pointerType !== "touch" && survolDisponible.matches && !petitEcran.matches) ouvrir();
    });
    groupe.addEventListener("pointerleave", event => {
        if (event.pointerType !== "touch" && survolDisponible.matches && !petitEcran.matches) fermerSousMenuArchivage();
    });
    window.addEventListener("resize", () => {
        if (!panneau.hidden) positionnerPanneau();
        else ajusterHauteurMenuEtape();
    });
}


// Réassociation manuelle d'un projet renommé dans le dossier Work.
function ouvrirReassociationDocumentWork(trigger) {
    const dialog = trigger.closest(".doc-item")?.querySelector(".document-work-dialog");
    if (!dialog) return;

    const select = dialog.querySelector(".document-work-select");
    const status = dialog.querySelector(".document-work-dialog-status");
    if (select) select.value = "";
    if (status) status.textContent = "";
    dialog.showModal();
}

function fermerReassociationDocumentWork(button) {
    const dialog = button.closest("dialog");
    if (dialog) dialog.close();
}

async function confirmerReassociationDocumentWork(button) {
    const dialog = button.closest("dialog");
    const select = dialog.querySelector(".document-work-select");
    const status = dialog.querySelector(".document-work-dialog-status");
    const nomFichier = select ? select.value : "";

    if (!nomFichier) {
        status.textContent = "Sélectionnez le fichier renommé.";
        return;
    }

    const csrfToken = document.querySelector("[name=csrfmiddlewaretoken]")?.value
        || document.cookie
            .split("; ")
            .find((cookie) => cookie.startsWith("csrftoken="))
            ?.split("=")[1];
    if (!csrfToken) {
        status.textContent = "Jeton de sécurité introuvable. Rechargez la page.";
        return;
    }

    button.disabled = true;
    status.textContent = "Réassociation en cours…";

    const donnees = new URLSearchParams({
        dossier_id: dialog.dataset.dossierId,
        document_id: dialog.dataset.documentId,
        nom_fichier: nomFichier,
    });

    try {
        const response = await fetch(dialog.dataset.url, {
            method: "POST",
            headers: {
                "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                "X-CSRFToken": csrfToken,
            },
            body: donnees.toString(),
        });
        const resultat = await response.json();
        if (!response.ok || !resultat.success) {
            throw new Error(resultat.error || "La réassociation a échoué.");
        }
        dialog.close();

        const attente = document.getElementById("envoi-acte-attente");
        const titreAttente = document.getElementById("attente-action-titre");
        const detailAttente = document.getElementById("attente-action-detail");
        if (titreAttente) titreAttente.textContent = "Actualisation du dossier en cours…";
        if (detailAttente) detailAttente.textContent = "Le document a été réassocié. Veuillez patienter.";
        if (attente) attente.hidden = false;

        // Laisse au navigateur le temps d'afficher l'écran de chargement
        // avant de relancer le rendu complet de la page.
        requestAnimationFrame(() => {
            requestAnimationFrame(() => window.location.reload());
        });
    } catch (erreur) {
        status.textContent = erreur.message;
        button.disabled = false;
    }
}



// ---------------------------------------------------------------------------
// ------- POP UP de validation du changement de groupe instructeur ----------
// ---------------------------------------------------------------------------
document.addEventListener("DOMContentLoaded", function() {
    const select = document.getElementById("select-changer-groupe");
    const form = document.getElementById("form-changer-groupe");

    if (!select || !form) return;

    select.addEventListener("change", function() {
        const selectedOption = select.options[select.selectedIndex].text;
        const confirmed = confirm("Voulez-vous vraiment affecter ce dossier au groupe : « " + selectedOption + " » ?");

        if (confirmed) {
            form.submit();
        } else {
            // Réinitialise le select sur le placeholder
            select.selectedIndex = 0;
        }
    });
});



// ------------------------------------------------------------------------------
// --------------------------- Bouton actualiser --------------------------------
// ------------------------------------------------------------------------------
document.addEventListener("DOMContentLoaded", function () {
    const refreshForm = document.querySelector(".refresh-doss form");
    const refreshButton = document.querySelector(".refresh-button");

    if (!refreshForm || !refreshButton) return;

    const statusEl = refreshForm.querySelector(".refresh-status");
    const etatUrl = refreshForm.dataset.etatUrl;
    const icon = refreshButton.dataset.icon;
    const synchroGlobaleEnCours = refreshButton.dataset.synchroGlobale === "true";

    const initialButtonHtml = refreshButton.innerHTML;
    const initialButtonDisabled = refreshButton.disabled;

    let pollingInterval = null;
    let clearMessageTimeout = null;
    let wasRunning = false;

    function afficherAlerteApiDemarcheNumerique(indisponible) {
        const alerte = document.getElementById("dn-api-unavailable-warning");
        if (!alerte) return;
        alerte.hidden = !indisponible;
    }

    if (synchroGlobaleEnCours) return;
    if (!etatUrl) return;

    function setButtonLoading() {
        refreshButton.disabled = true;
        refreshButton.innerHTML = `
            <img src="${icon}" class="refresh-icon" />
            Traitement en cours...
        `;
    }

    function setButtonDefault() {
        refreshButton.disabled = initialButtonDisabled;
        refreshButton.innerHTML = initialButtonHtml;
    }

    function setStatus(message = "", statut = null) {
        if (!statusEl) return;

        statusEl.textContent = message;
        statusEl.classList.remove("running", "success", "error");

        if (statut) {
            statusEl.classList.add(statut);
        }

        if (clearMessageTimeout) {
            clearTimeout(clearMessageTimeout);
            clearMessageTimeout = null;
        }

        if ((statut === "success" || statut === "error") && message) {
            clearMessageTimeout = setTimeout(() => {
                statusEl.textContent = "";
                statusEl.classList.remove("success", "error");
            }, 5000);
        }
    }

    async function checkStatus() {
        try {
            const response = await fetch(etatUrl, {
                headers: { "X-Requested-With": "XMLHttpRequest" }
            });

            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }

            const data = await response.json();
            afficherAlerteApiDemarcheNumerique(data.dn_api_indisponible);

            if (data.en_cours) {
                wasRunning = true;
                setButtonLoading();
                setStatus();
                return;
            }

            if (pollingInterval) {
                clearInterval(pollingInterval);
                pollingInterval = null;
            }

            setButtonDefault();

            if (data.statut === "success") {
                if (wasRunning) {
                    setStatus(data.message || "Actualisation terminée.", "success");
                    setTimeout(() => window.location.reload(), 5000);
                } else {
                    setStatus("", null);
                }
                return;
            }

            if (data.statut === "error") {
                if (wasRunning) {
                    setStatus(data.message || "Erreur lors de l'actualisation.", "error");
                } else {
                    setStatus("", null);
                }
                return;
            }

            setStatus("", null);

        } catch (error) {
            console.error("Erreur lors du polling de l'actualisation du dossier :", error);

            if (pollingInterval) {
                clearInterval(pollingInterval);
                pollingInterval = null;
            }

            setButtonDefault();
            setStatus("Erreur lors de la récupération de l'état.", "error");
        }
    }

    function startPolling() {
        if (pollingInterval) return;
        pollingInterval = setInterval(checkStatus, 2000);
        checkStatus();
    }

    refreshForm.addEventListener("submit", function () {
        wasRunning = true;
        setButtonLoading();
        setStatus();
    });

    checkStatus().then(() => {
        if (refreshButton.disabled) {
            startPolling();
        }
    });
});



// ------------------------------------------------------------------
// --------------------------- NOTES --------------------------------
// ------------------------------------------------------------------

// Pop up confirmer suppression annexe
function confirmerSuppressionAnnexe(bouton) {
    const ok = confirm("Êtes-vous sûr de vouloir supprimer définitivement cette annexe du dossier ?");
    if (ok) {
        bouton.closest("form").requestSubmit();
    }
}


function copierPath(button, path) {
    if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(path)
            .then(() => afficherFeedbackCopie(button))
            .catch(err => fallbackCopie(button, path, err));
    } else {
        fallbackCopie(button, path);
    }
}

function afficherFeedbackCopie(button) {
    const feedback = button.closest('.document-avec-apercu')?.querySelector('.fiche-suivi-copie-feedback')
        || button.closest(".annexe-item")?.querySelector(".copie-feedback") || button.nextElementSibling;
    if (!feedback) return;

    feedback.classList.add("show");
    clearTimeout(feedback._copyTimeout);
    feedback._copyTimeout = setTimeout(() => {
        feedback.classList.remove("show");
    }, 2000);
}

function fallbackCopie(button, path, originalError = null) {
    try {
        const textarea = document.createElement("textarea");
        textarea.value = path;
        textarea.setAttribute("readonly", "");
        textarea.style.position = "fixed";
        textarea.style.left = "-9999px";
        document.body.appendChild(textarea);

        textarea.select();
        textarea.setSelectionRange(0, textarea.value.length);

        const ok = document.execCommand("copy");
        document.body.removeChild(textarea);

        if (ok) {
            afficherFeedbackCopie(button);
        } else {
            throw new Error("Copie impossible");
        }
    } catch (err) {
        alert(
            "Erreur lors de la copie du chemin."
            + (originalError ? "\nCause initiale : " + originalError : "")
        );
    }
}


// Sauvegarde automatique brouillon note
document.addEventListener("DOMContentLoaded", function () {

    const textarea = document.getElementById("nouvelle-note-textarea");
    if (!textarea) return;

    const userEmail = textarea.dataset.user;
    const dossierId = textarea.dataset.dossier;

    if (!userEmail || !dossierId) return;

    const storageKey = `note_temp_${userEmail}_${dossierId}`;

    // restauration
    const saved = localStorage.getItem(storageKey);
    if (saved !== null) { textarea.value = saved; }

    // sauvegarde
    textarea.addEventListener("input", function () { localStorage.setItem(storageKey, textarea.value); });

    // suppression après envoi
    const form = textarea.closest("form");
    if (form) {
        form.addEventListener("submit", function () { localStorage.removeItem(storageKey); });
    }
});



// ------------------------------------------------------------------
// --------------------- Nom du dossier éditable --------------------
// ------------------------------------------------------------------
document.addEventListener("DOMContentLoaded", function () {
    const bloc = document.getElementById("nomDossierBloc");
    if (!bloc) return;

    const btnEdit = document.getElementById("btnEditNom");
    const btnValidate = document.getElementById("btnValidateNom");
    const texte = document.getElementById("nomDossierTexte");
    const input = document.getElementById("nomDossierInput");

    if (!btnEdit || !btnValidate || !texte || !input) return;

    const saveUrl = bloc.dataset.saveUrl;
    if (!saveUrl) return;

    function getCookie(name) {
        const value = `; ${document.cookie}`;
        const parts = value.split(`; ${name}=`);
        if (parts.length === 2) return parts.pop().split(";").shift();
        return "";
    }

    const csrfToken = getCookie("csrftoken");
    let oldValue = input.value || "";

    function enterEditMode() {
        oldValue = input.value || texte.textContent.trim() || "";
        bloc.classList.add("is-editing");
        input.focus();
        input.select();
    }

    function exitEditMode(reset = true) {
        if (reset) input.value = oldValue;
        bloc.classList.remove("is-editing");
    }

    async function save() {
        const newValue = (input.value || "").trim();

        if (!newValue) {
            exitEditMode(true);
            return;
        }

        try {
            const resp = await fetch(saveUrl, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": csrfToken,
                    "X-Requested-With": "XMLHttpRequest",
                },
                body: JSON.stringify({
                    nom_dossier_plus_parlant: newValue
                }),
            });

            if (!resp.ok) {
                throw new Error("HTTP " + resp.status);
            }

            const data = await resp.json();

            texte.textContent = data.nom_dossier_plus_parlant;
            input.value = data.nom_dossier_plus_parlant;

            exitEditMode(false);
        } catch (e) {
            console.error(e);
            exitEditMode(true);
            alert("Impossible d'enregistrer le nom du dossier.");
        }
    }

    btnEdit.addEventListener("click", function (e) {
        e.stopPropagation();
        enterEditMode();
    });

    btnValidate.addEventListener("click", function (e) {
        e.stopPropagation();
        save();
    });

    input.addEventListener("keydown", function (e) {
        if (e.key === "Enter") {
            e.preventDefault();
            save();
        } else if (e.key === "Escape") {
            e.preventDefault();
            exitEditMode(true);
        }
    });

    document.addEventListener("mousedown", function (e) {
        if (!bloc.classList.contains("is-editing")) return;
        if (!bloc.contains(e.target)) {
            exitEditMode(true);
        }
    });
});



// ------------------------------------------------------------------
// --------------------- RELIER DOSSIER DM et DN --------------------
// ------------------------------------------------------------------
// Menu déroulant pour relier 2 Dossiers (DM - DN)
document.addEventListener("DOMContentLoaded", function () {
    const toggleBtn = document.getElementById("toggle-liaison-ds");
    const formBloc = document.getElementById("form-liaison-ds");

    if (!toggleBtn || !formBloc) return;

    // Ouvrir / fermer avec le bouton
    toggleBtn.addEventListener("click", function (e) {
        e.stopPropagation(); // empêche fermeture immédiate
        formBloc.classList.toggle("open");
    });

    // Empêche fermeture quand on clique DANS le menu
    formBloc.addEventListener("click", function (e) {
        e.stopPropagation();
    });

    // Fermer si clic ailleurs
    document.addEventListener("click", function () {
        formBloc.classList.remove("open");
    });
});


// Afficher le formulaire de correction d'un acte signé uniquement sur demande
document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll(".remplacer-acte-toggle").forEach(function (toggleBtn) {
        const formId = toggleBtn.getAttribute("aria-controls");
        const form = document.getElementById(formId);

        if (!form) return;

        toggleBtn.addEventListener("click", function (event) {
            event.stopPropagation();
            const doitAfficher = form.hidden;
            form.hidden = !doitAfficher;
            toggleBtn.setAttribute("aria-expanded", String(doitAfficher));
        });
    });
});


// Activer l'édition d'une note appartenant à l'utilisateur connecté
document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll(".note-edit-toggle").forEach(function (editButton) {
        editButton.addEventListener("click", function () {
            const noteItem = editButton.closest(".note-item");
            const textarea = noteItem?.querySelector('textarea[name="note"]');

            if (!noteItem || !textarea) return;

            if (noteItem.classList.contains("is-editing")) {
                textarea.value = textarea.dataset.valeurInitiale || textarea.value;
                textarea.readOnly = true;
                noteItem.classList.remove("is-editing");
                editButton.setAttribute("aria-label", "Modifier la note");
                editButton.setAttribute("title", "Modifier la note");
                ajusterHauteurNote(textarea);
                return;
            }

            textarea.dataset.valeurInitiale = textarea.value;
            noteItem.classList.add("is-editing");
            textarea.readOnly = false;
            editButton.setAttribute("aria-label", "Fermer l'édition sans enregistrer");
            editButton.setAttribute("title", "Fermer l'édition sans enregistrer");
            textarea.focus();
            textarea.setSelectionRange(textarea.value.length, textarea.value.length);
        });
    });

    function ajusterHauteurNote(textarea) {
        textarea.style.height = "auto";
        textarea.style.height = `${textarea.scrollHeight}px`;
    }

    document.querySelectorAll('.note-item textarea[name="note"]').forEach(function (textarea) {
        ajusterHauteurNote(textarea);
        textarea.addEventListener("input", function () {
            ajusterHauteurNote(textarea);
        });
    });
});


// Conserver la position après une note ou la suppression d'une annexe.
document.addEventListener("DOMContentLoaded", function () {
    const scrollKey = `notes-scroll:${window.location.pathname}`;

    document.querySelectorAll(".notes_instructeurs form.form-note, .notes_instructeurs .form-supprimer-annexe").forEach(function (form) {
        form.addEventListener("submit", function (event) {
            if (event.defaultPrevented) return;
            try {
                sessionStorage.setItem(scrollKey, String(window.scrollY));
            } catch { /* Ne pas bloquer l'enregistrement si le stockage est indisponible. */ }
        });
    });

    const savedScroll = sessionStorage.getItem(scrollKey);
    if (savedScroll === null) return;

    sessionStorage.removeItem(scrollKey);
    window.addEventListener("load", function () {
        requestAnimationFrame(function () {
            requestAnimationFrame(function () {
                window.scrollTo(0, Number(savedScroll));
            });
        });
    }, { once: true });
});


// POP UP de confirmation pour la création d'une liaison
document.addEventListener("DOMContentLoaded", function () {
    const formLiaison = document.getElementById("form-liaison-manif-dn");

    if (!formLiaison) return;

    formLiaison.addEventListener("submit", function (e) {
        const confirmation = confirm(
            "Êtes-vous sûr de vouloir lier ces deux dossiers ?\n\nCette action sera irréversible."
        );

        if (!confirmation) {
            e.preventDefault();
        }
    });
});


// ------------------------------------------------------------------
// ------------------------ AJOUTER PJ SUR DM -----------------------
// ------------------------------------------------------------------

function masquerToutesZonesComplementaires() {
    const zones = document.querySelectorAll(".zone-complement");
    zones.forEach(zone => zone.classList.remove("show"));
}

function fermerMenuEtape() {
    const menuContent = document.getElementById("etapeMenuContent");
    const menuWrapper = document.querySelector(".etat-badge-menu-dropdown");

    if (menuContent && menuWrapper) {
        fermerSousMenuArchivage();
        menuContent.classList.remove("show");
        menuWrapper.classList.remove("open");
        menuWrapper.style.marginBottom = "";
    }
}

function afficherFormulaireDeposerPJ_DeclarationManifestations() {
    const formulaire = document.getElementById("formulaire-deposer-pj-dm");

    if (formulaire.classList.contains("show")) {
        // Déjà ouvert → on ferme
        formulaire.classList.remove("show");
    } else {
        // Fermé → on ouvre
        masquerToutesZonesComplementaires();
        formulaire.classList.add("show");
        fermerMenuEtape();
    }
}


function toggleNotificationAgents(button) {
    const wrapper = button.closest(".notification-agents-wrapper");
    const panel = wrapper?.querySelector(".notification-agents-panel");
    if (!panel) return;
    const doitOuvrir = panel.hidden;
    document.querySelectorAll(".notification-agents-panel").forEach((item) => { item.hidden = true; });
    panel.hidden = !doitOuvrir;
    button.setAttribute("aria-expanded", String(doitOuvrir));
}

function fermerNotificationAgents(button) {
    const panel = button.closest(".notification-agents-panel");
    const trigger = panel?.closest(".notification-agents-wrapper")?.querySelector(".btn-notifier-agents");
    if (panel) panel.hidden = true;
    if (trigger) trigger.setAttribute("aria-expanded", "false");
}

async function envoyerNotificationAgents(event, form) {
    event.preventDefault();
    const coches = [...form.querySelectorAll('input[type="hidden"][name="agents[]"]')];
    const status = form.querySelector(".notification-agents-status");
    const nombre = coches.length;
    if (!nombre) {
        status.textContent = "Sélectionnez au moins un destinataire.";
        status.className = "notification-agents-status error";
        return;
    }
    if (!confirm(`Confirmez-vous l’envoi de cette notification à ${nombre} destinataire(s) ?`)) return;

    const loading = document.querySelector(".notification-agents-loading");
    const submit = form.querySelector("button[type=submit]");
    let navigationEnCours = false;
    if (loading?.classList.contains("notification-agents-loading")) loading.hidden = false;
    submit.disabled = true;
    try {
        // Laisser le navigateur afficher le calque et le flou avant l'appel réseau.
        await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        const response = await fetch(form.dataset.url, {
            method: "POST",
            body: new FormData(form),
            headers: {"X-Requested-With": "XMLHttpRequest"},
        });
        const resultat = await response.json();
        if (resultat.redirect_url) {
            navigationEnCours = true;
            window.location.assign(resultat.redirect_url);
            return;
        }
        throw new Error(resultat.error || "L’envoi a échoué.");
    } catch (erreur) {
        fermerNotificationAgents(form.querySelector(".notification-agents-close"));
        window.alert(erreur.message);
        navigationEnCours = true;
        window.location.reload();
    } finally {
        if (!navigationEnCours && loading?.classList.contains("notification-agents-loading")) {
            loading.hidden = true;
        }
        submit.disabled = false;
    }
}

function filtrerAgentsNotification(input) {
    const picker = input.closest(".notification-agent-picker");
    const suggestions = picker.querySelector(".notification-agent-suggestions");
    const recherche = input.value.trim().toLocaleLowerCase("fr");
    let resultatVisible = false;

    suggestions.querySelectorAll("button[data-agent-id]").forEach((option) => {
        const texte = `${option.dataset.agentLabel} ${option.dataset.agentEmail}`.toLocaleLowerCase("fr");
        const visible = option.dataset.selected !== "true" && texte.includes(recherche);
        option.hidden = !visible;
        resultatVisible = resultatVisible || visible;
    });
    suggestions.hidden = !resultatVisible;
}

function ajouterAgentNotification(option) {
    const picker = option.closest(".notification-agent-picker");
    const form = picker.closest("form");
    const id = option.dataset.agentId;
    const inputName = picker.dataset.inputName;
    if (picker.querySelector(`input[value="${CSS.escape(id)}"]`)) return;
    if (form.querySelector(`.notification-agent-picker:not([data-input-name="${inputName}"]) input[value="${CSS.escape(id)}"]`)) {
        window.alert("Ce destinataire est déjà sélectionné dans l’autre liste.");
        return;
    }

    const inputCache = document.createElement("input");
    inputCache.type = "hidden";
    inputCache.name = inputName;
    inputCache.value = id;
    picker.querySelector(".notification-agent-hidden-inputs").appendChild(inputCache);

    const chip = document.createElement("span");
    chip.className = "notification-agent-chip";
    chip.dataset.agentId = id;
    const libelle = document.createElement("span");
    libelle.textContent = option.dataset.agentLabel;
    const retirer = document.createElement("button");
    retirer.type = "button";
    retirer.setAttribute("aria-label", `Retirer ${option.dataset.agentLabel}`);
    retirer.textContent = "×";
    retirer.addEventListener("click", () => retirerAgentNotification(picker, id));
    chip.append(libelle, retirer);
    picker.querySelector(".notification-agent-chips").appendChild(chip);

    option.dataset.selected = "true";
    option.hidden = true;
    const recherche = picker.querySelector(".notification-agent-search");
    recherche.value = "";
    picker.querySelector(".notification-agent-suggestions").hidden = true;
    recherche.focus();
}

function retirerAgentNotification(picker, id) {
    picker.querySelector(`input[value="${CSS.escape(id)}"]`)?.remove();
    picker.querySelector(`.notification-agent-chip[data-agent-id="${CSS.escape(id)}"]`)?.remove();
    const option = picker.querySelector(`.notification-agent-suggestions button[data-agent-id="${CSS.escape(id)}"]`);
    if (option) option.dataset.selected = "false";
    filtrerAgentsNotification(picker.querySelector(".notification-agent-search"));
}

document.addEventListener("click", (event) => {
    document.querySelectorAll(".notification-agent-picker").forEach((picker) => {
        if (!picker.contains(event.target)) {
            picker.querySelector(".notification-agent-suggestions").hidden = true;
        }
    });
});





