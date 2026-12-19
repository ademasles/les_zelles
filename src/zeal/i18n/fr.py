"""French for every English text an estimator reads.

Keys are the texts as the code writes them in English. ``{name}`` slots carry values; a
"context|text" key tells apart two meanings of one English text. A space written before
":", ";", "?" or "!" becomes a non-breaking one, as French typesetting wants.
"""

from __future__ import annotations

# The fields of a spec sheet, and the sections and kinds of a recap.
_FIELDS = {
    "Frame material": "Matériau des menuiseries",
    "Opening types": "Types d'ouverture",
    "Profile system": "Gamme de profilés",
    "Colors": "Coloris",
    "Finish": "Finition",
    "Glazing composition": "Composition du vitrage",
    "Glazing type": "Type de vitrage",
    "Safety glazing": "Vitrage de sécurité",
    "Spacer": "Intercalaire",
    "Uw (window)": "Uw (fenêtre)",
    "Ug (glazing)": "Ug (vitrage)",
    "Ujn (day-night)": "Ujn (jour-nuit)",
    "Sw (solar factor)": "Sw (facteur solaire)",
    "TLw (light transmission)": "TLw (transmission lumineuse)",
    "AEV classification": "Classement AEV",
    "Acoustic insulation": "Performance acoustique",
    "Burglary resistance": "Résistance à l'effraction",
    "Hardware": "Quincaillerie",
    "Fire rating": "Résistance au feu",
    "Shutters and sun protection": "Occultations et protections solaires",
    "Air inlets": "Entrées d'air",
    "Accessibility": "Accessibilité",
    "Installation": "Pose",
    "Standards": "Normes",
    "Certifications and labels": "Certifications et labels",
    "Regulations": "Réglementation",
}
_SECTIONS = {
    "Materials and finishes": "Matériaux et finitions",
    "Glazing": "Vitrage",
    "Thermal and solar": "Thermique et solaire",
    "Weather tightness": "Étanchéité (AEV)",
    "Weather tightness (AEV)": "Étanchéité (AEV)",
    "Acoustics": "Acoustique",
    "Security and hardware": "Sécurité et quincaillerie",
    "Equipment": "Équipements",
    "Shutters and ventilation": "Occultations et ventilation",
    "Compliance": "Conformité",
    "Standards, labels and regulations": "Normes, labels et réglementation",
    "Other values (no row of this form takes them)": (
        "Autres valeurs (aucune rubrique de ce formulaire ne les prend)"
    ),
    "General clauses": "Clauses générales",
}
_KINDS = {
    "Window": "Fenêtre",
    "Door": "Porte",
    "Glazed facade": "Façade vitrée",
    "Shutter": "Occultation",
    "Accessory": "Accessoire",
    "Other trade": "Autre lot",
    "Other work": "Autres travaux",
    "Price list": "Bordereau de prix",
}

# The recap workbook: its sheets, columns, head rows and notes.
_WORKBOOK = {
    "Recap": "Récap",
    "Sources": "Sources",
    "To check": "À vérifier",
    "Questions": "Questions",
    "Empty cells": "Cases vides",
    "Not on an item": "Hors ouvrage",
    "DPGF": "DPGF",
    "Technical recap (draft) - {filename}": "Récapitulatif technique (brouillon) - {filename}",
    "Type": "Type",
    "Marks": "Repères",
    "Sizes (mm)": "Dimensions (mm)",
    "Chapter": "Chapitre",
    "Priced apart": "Chiffré à part",
    "DPGF lines": "Lignes DPGF",
    "Column": "Colonne",
    "Row": "Rubrique",
    "dpgf|Row": "Ligne",
    "Value": "Valeur",
    "Page": "Page",
    "Pages": "Pages",
    "Inherited": "Hérité",
    "Quote": "Citation",
    "Review": "Revue",
    "Why": "Pourquoi",
    "Items": "Ouvrages",
    "Item": "Ouvrage",
    "Question": "Question",
    "Where": "Où",
    "Article": "Article",
    "Field": "Champ",
    "Linked by": "Lié par",
    "dpgf|Check": "À vérifier",
    "Sheet": "Feuille",
    "Designation": "Désignation",
    "Unit": "Unité",
    "Quantity": "Quantité",
    "Sizes": "Dimensions",
    "yes": "oui",
    "number": "numéro",
    "title": "titre",
    "mark": "repère",
    "words": "mots",
    "edited (draft: {drafted})": "corrigée (brouillon : {drafted})",
    "added": "ajoutée",
    "written {written}": "écrit {written}",
    "part": "partie",
    "minimum": "minimum",
    "maximum": "maximum",
    "row {row}": "ligne {row}",
    "≈ row {row}": "≈ ligne {row}",
    "↑ read in a general clause of the item's chapter, not under the item itself": (
        "↑ lu dans une clause générale du chapitre de l'ouvrage, pas sous l'ouvrage lui-même"
    ),
    "lines of rules often wrong are on the To check sheet": (
        "les lignes des règles souvent fausses sont sur la feuille À vérifier"
    ),
    "classes or colours an item shows two of are on the Questions sheet": (
        "les classes ou couleurs qu'un ouvrage montre en double sont sur la feuille Questions"
    ),
    "cells an item needs that nothing read fills are on the Empty cells sheet": (
        "les cases nécessaires à un ouvrage que rien de lu ne remplit sont sur la feuille"
        " Cases vides"
    ),
    "{n} DPGF line carries an article number this CCTP does not have (DPGF sheet)": (
        "{n} ligne du DPGF porte un numéro d'article absent de ce CCTP (feuille DPGF)"
    ),
    "{n} DPGF lines carry an article number this CCTP does not have (DPGF sheet)": (
        "{n} lignes du DPGF portent un numéro d'article absent de ce CCTP (feuille DPGF)"
    ),
}

# Why a line is offered to check, and the doubts on a DPGF line's link.
_NOTES = {
    "its article applies to: {where}": "son article s'applique à : {where}",
    "its rule was right {right} times in {offered} on public tenders": (
        "sa règle a eu raison {right} fois sur {offered} sur des marchés publics"
    ),
    "the door gives no fire rating of its own": "la porte ne donne pas de résistance au feu propre",
    "the item's own text says its glass is not laminated": (
        "le texte de l'ouvrage dit que son vitrage n'est pas feuilleté"
    ),
    "the steel door's own text names no glass": (
        "le texte de la porte métallique ne nomme aucun vitrage"
    ),
    "one of the products its general chapter lists": (
        "un des produits que liste son chapitre général"
    ),
    "no article of the CCTP has this number": "aucun article du CCTP ne porte ce numéro",
    "the CCTP numbers it {number}": "le CCTP le numérote {number}",
    "it names one part of a composed frame": "il ne désigne qu'une partie d'un châssis composé",
    "prices the site or a provision, not a joinery item": (
        "il chiffre le chantier ou une provision, pas un ouvrage de menuiserie"
    ),
    "its words name {item}": "ses mots désignent {item}",
    # a line held from its item's cell because which of two values holds is asked
    "asked: the tender gives this item another frame material": (
        "question posée : le marché donne à cet ouvrage un autre matériau"
    ),
    "asked: the tender gives this item another AEV class": (
        "question posée : le marché donne à cet ouvrage une autre classe AEV"
    ),
    "asked: the tender gives this item another fire rating": (
        "question posée : le marché donne à cet ouvrage une autre résistance au feu"
    ),
    "asked: the tender gives this item another burglary resistance": (
        "question posée : le marché donne à cet ouvrage une autre résistance à l'effraction"
    ),
    "asked: the tender gives this item another colour": (
        "question posée : le marché donne à cet ouvrage une autre couleur"
    ),
    "asked: the tender gives this item another value": (
        "question posée : le marché donne à cet ouvrage une autre valeur"
    ),
    # what the check of a value against its source says of it
    "no citation": "aucune citation",
    "quote not found in source (best match {score})": (
        "citation introuvable dans le texte (meilleure correspondance {score})"
    ),
    "value failed validation": "la valeur n'a pas passé la validation",
    "the value is not in the quoted text": "la valeur n'est pas dans le texte cité",
    "the number is not in the quoted text": "le nombre n'est pas dans le texte cité",
    "confirmed by rules and LLM": "confirmée par les règles et le modèle",
    "empty value": "valeur vide",
    "no valid AEV class found": "aucune classe AEV valide trouvée",
    "no number found": "aucun nombre trouvé",
    "{number} is outside the plausible range {low}-{high}": (
        "{number} est hors de la plage plausible {low}-{high}"
    ),
    "RAL {code} is not a RAL Classic code": "RAL {code} n'est pas un code RAL Classic",
}

# The questions a recap asks: which value holds, and what fills an empty cell.
_QUESTIONS = {
    "frame material": "matériau",
    "AEV class": "classe AEV",
    "fire rating": "résistance au feu",
    "burglary resistance": "résistance à l'effraction",
    "colour": "couleur",
    "{values} or {last}?": "{values} ou {last} ?",
    "{values} or {last} ({label})?": "{values} ou {last} ({label}) ?",
    "Which frame material?": "Quel matériau ?",
    "Which glazing?": "Quel vitrage ?",
    "Which Uw?": "Quel Uw ?",
    "Which colour?": "Quelle couleur ?",
    "None was read for it": "Rien n'a été lu pour cet ouvrage",
    "None was read for them": "Rien n'a été lu pour ces ouvrages",
    "{who} has {said}": "{who} indique {said}",
    " and ": " et ",
    "This server asks for your key": "Ce serveur demande votre clé",
    "Sign out": "Se déconnecter",
    "Forget the key on this browser": "Oublier la clé sur ce navigateur",
    "Signed in as {name}": "Connecté en tant que {name}",
    "Signed in as {name} (administrator)": "Connecté en tant que {name} (administrateur)",
    "Use it": "L'utiliser",
    "API key needed": "Clé d'API requise",
}

# What a running analysis says it is doing, and what the product check finds.
_PROGRESS = {
    "Queued": "En attente",
    "Starting": "Démarrage",
    "Failed": "Échec",
    "Done": "Terminé",
    "Reading the document": "Lecture du document",
    "Splitting {pages} pages by article": "Découpage des {pages} pages par article",
    "Splitting unpaginated pages by article": "Découpage du document par article",
    "Indexing {n} passages": "Indexation de {n} passages",
    "Extracting values with domain rules": "Lecture des valeurs par les règles métier",
    "Reading {reading} with {model}: {plan}": "Lecture {reading} avec {model} : {plan}",
    "the joinery articles": "des articles de menuiserie",
    "the specification": "du CCTP",
    "{calls} calls, about {tokens} tokens of prompt, {cost}": (
        "{calls} appels, environ {tokens} jetons de consigne, {cost}"
    ),
    "cost unknown": "coût inconnu",
    "no charge": "sans frais",
    "under $0.01": "moins de 0,01 $",
    "about ${cost}": "environ {cost} $",
    "Checking every value against the source": "Vérification de chaque valeur dans le texte",
    "Writing the estimator brief": "Rédaction de la note de synthèse",
    "{n} requirements extracted": "{n} exigences extraites",
    "pass": "conforme",
    "fail": "non conforme",
    "review": "à revoir",
    "unknown": "inconnu",
    "offered {offered} vs required {required}": "{offered} proposé, {required} exigé",
    "product has no {part} class": "le produit n'a pas de classe {part}",
    "{part}: test methods differ ({have} vs {need})": (
        "{part} : méthodes d'essai différentes ({have} proposé, {need} exigé)"
    ),
    "{part}: {have} vs {need}": "{part} : {have} proposé, {need} exigé",
    "not declared for this product": "non déclaré pour ce produit",
    "required value is not numeric": "la valeur exigée n'est pas numérique",
    "air": "air",
    "water": "eau",
    "wind": "vent",
    "same material": "même matériau",
    "different material": "matériau différent",
    "color available": "coloris disponible",
    "check color availability": "vérifier la disponibilité du coloris",
}

# What the API answers when it refuses a request.
_ERRORS = {
    "invalid or missing API key": "clé d'API invalide ou manquante",
    "document not found or not analysed yet": "document introuvable ou pas encore analysé",
    "document not found": "document introuvable",
    "chunk not found": "passage introuvable",
    "job not found": "tâche introuvable",
    "not found": "introuvable",
    "no page rendition for this document": "aucun rendu des pages pour ce document",
    "page out of range": "page hors du document",
    "file larger than {mb} MB": "fichier de plus de {mb} Mo",
    "unsupported file type: {name}": "type de fichier non pris en charge : {name}",
    "text file is not UTF-8": "le fichier texte n'est pas en UTF-8",
    "no hand-over sheet is set (ZEAL_RECAP_TEMPLATE)": (
        "aucune fiche de transmission n'est définie (ZEAL_RECAP_TEMPLATE)"
    ),
    "an edited or added line needs its text": "une ligne corrigée ou ajoutée doit avoir un texte",
    "{name}: a DPGF is read from .xlsx or .xlsm (save an .xls as .xlsx)": (
        "{name} : un DPGF se lit en .xlsx ou .xlsm (enregistrez un .xls en .xlsx)"
    ),
    "{name}: over {cells} cells, more than a DPGF holds": (
        "{name} : plus de {cells} cellules, plus que n'en contient un DPGF"
    ),
    "could not read the DPGF: {error}": "impossible de lire le DPGF : {error}",
    "the agent needs an LLM: set ZEAL_LLM_MODEL": (
        "l'agent a besoin d'un modèle de langage : renseignez ZEAL_LLM_MODEL"
    ),
}

# The web app.
_APP = {
    "Zeal · CCTP analysis": "Zeal · analyse de CCTP",
    "CCTP analysis": "analyse de CCTP",
    "Drop a CCTP": "Déposez un CCTP",
    "PDF, DOCX, TXT or MD": "PDF, DOCX, TXT ou MD",
    "Documents": "Documents",
    "Turn a CCTP into a cited spec sheet": "Transformez un CCTP en fiche technique sourcée",
    "Every value links to the sentence it comes from. Values whose quote cannot be found in"
    " the source are flagged, never shown as verified.": (
        "Chaque valeur renvoie à la phrase d'où elle vient. Une valeur dont la citation est"
        " introuvable dans le texte est signalée, jamais montrée comme vérifiée."
    ),
    "One column per joinery item, each value with its page": (
        "Une colonne par ouvrage de menuiserie, chaque valeur avec sa page"
    ),
    "Recap + DPGF": "Récap + DPGF",
    "The recap with the tender's DPGF (.xlsx): quantities, marks and sizes per item": (
        "Le récap avec le DPGF du marché (.xlsx) : quantités, repères et dimensions par ouvrage"
    ),
    "Excel": "Excel",
    "CSV": "CSV",
    "JSON": "JSON",
    "Spec sheet": "Fiche technique",
    "Recap review": "Revue du récap",
    "Ask": "Interroger",
    "Product check": "Vérifier un produit",
    "Questions to the client": "Questions au maître d'ouvrage",
    "Knowledge graph": "Graphe",
    "Filter values, scopes, fields": "Filtrer valeurs, portées, champs",
    "verified only": "vérifiées seulement",
    "Draft keys": "Clés brouillon",
    "The lines as they stand after your review, as draft answer keys (expected.draft.json"
    " and items.draft.json)": (
        "Les lignes telles qu'après votre revue, en clés de correction brouillon"
        " (expected.draft.json et items.draft.json)"
    ),
    "Click a line to see its source. ✎ corrects it, ✕ removes it, ↺ brings back the draft, +"
    " adds a line to the cell. A change to a general clause also changes the items that"
    " inherit it (↑). Lines in italics, marked ?, come from rules that are often wrong: they"
    " stay out of the recap unless ✓ takes them in. A clause several items inherit is offered"
    " once, with the number of items, and ✓ takes it on all of them. The Recap download"
    " carries your review.": (
        "Cliquez une ligne pour voir sa source. ✎ la corrige, ✕ la retire, ↺ rétablit le"
        " brouillon, + ajoute une ligne à la case. Corriger une clause générale corrige aussi"
        " les ouvrages qui en héritent (↑). Les lignes en italique, marquées ?, viennent de"
        " règles souvent fausses : elles restent hors du récap tant que ✓ ne les y prend pas."
        " Une clause dont héritent plusieurs ouvrages est proposée une fois, avec le nombre"
        " d'ouvrages, et ✓ la prend sur tous. Le récap téléchargé reprend votre revue."
    ),
    "e.g. Quelle performance acoustique pour les façades sur rue ?": (
        "ex. Quelle performance acoustique pour les façades sur rue ?"
    ),
    "agent": "agent",
    "Name": "Nom",
    "My range": "Ma gamme",
    "Material": "Matériau",
    "Security": "Sécurité",
    "Lots, articles, passages, requirements and the standards they cite. Drag to explore;"
    " click a node for details.": (
        "Lots, articles, passages, exigences et les normes qu'elles citent. Faites glisser pour"
        " explorer ; cliquez un nœud pour son détail."
    ),
    "Close": "Fermer",
    "Source page with the cited passage highlighted": "Page source, passage cité surligné",
    "Switch to English": "Passer en anglais",
    "Switch to French": "Passer en français",
    "Could not read the DPGF": "Impossible de lire le DPGF",
    "Upload failed": "Échec de l'envoi",
    "Failed: {error}": "Échec : {error}",
    "pending": "en cours",
    "ready": "prêt",
    "failed": "échec",
    "{n} values": "{n} valeurs",
    "No lot detected": "Aucun lot détecté",
    "analysed with {model}": "analysé avec {model}",
    "Requirements": "Exigences",
    "Verified": "Vérifiées",
    "Field coverage": "Couverture des champs",
    "Conflicts": "Conflits",
    "LLM cost": "Coût du modèle",
    "Time": "Durée",
    "n/a": "n.d.",
    "Applies to": "S'applique à",
    "Source": "Source",
    "Status": "Statut",
    "verified": "vérifiée",
    "unverified": "non vérifiée",
    "invalid": "invalide",
    "rules": "règles",
    "llm": "modèle",
    "Right": "Juste",
    "Wrong": "Faux",
    "thanks": "merci",
    "No requirement matches.": "Aucune exigence ne correspond.",
    "match {score}": "correspondance {score}",
    "Draft: {drafted}": "Brouillon : {drafted}",
    "Added in the review": "Ajoutée à la revue",
    "Bring it back": "La rétablir",
    "Correct": "Corriger",
    "Remove": "Retirer",
    "Delete this document, its analysis and its review": "Supprimer ce document, son analyse et sa revue",
    "Delete this document for good? Its file, its analysis and the review of its recap are removed.": (
        "Supprimer ce document pour de bon ? Son fichier, son analyse et la revue de son récap "
        "sont effacés."
    ),
    "Could not delete": "Suppression impossible",
    "Back to the draft": "Revenir au brouillon",
    "{n} item": "{n} ouvrage",
    "{n} items": "{n} ouvrages",
    "{n} item: {items}": "{n} ouvrage : {items}",
    "{n} items: {items}": "{n} ouvrages : {items}",
    "To check: {why}.": "À vérifier : {why}.",
    "its rule is often wrong": "sa règle se trompe souvent",
    "Taking it takes it on the {items} that inherit it.": (
        "La prendre la prend sur les {items} qui en héritent."
    ),
    "Take it into the recap": "La prendre dans le récap",
    "under a minute": "moins d'une minute",
    "{n} min": "{n} min",
    "{pct} of the {n} drafted lines kept as they are": (
        "{pct} des {n} lignes proposées gardées telles quelles"
    ),
    "{n} corrected": "{n} corrigées",
    "{n} removed": "{n} retirées",
    "{n} added": "{n} ajoutées",
    "{n} lines to check": "{n} lignes à vérifier",
    "{n} taken": "{n} prises",
    "{time} from your first change to your last": (
        "{time} de votre première modification à la dernière"
    ),
    "{n} earlier changes name lines the draft no longer shows": (
        "{n} modifications antérieures visent des lignes que le brouillon ne montre plus"
    ),
    "Add a line": "Ajouter une ligne",
    "{n} question to ask": "{n} question à poser",
    "{n} questions to ask": "{n} questions à poser",
    "an item is given two classes or colours where it takes one": (
        "un ouvrage reçoit deux classes ou couleurs là où il n'en prend qu'une"
    ),
    "{n} question on empty cells": "{n} question sur des cases vides",
    "{n} questions on empty cells": "{n} questions sur des cases vides",
    "an item needs its frame material, glazing, Uw or colour: read its article, then ask": (
        "un ouvrage a besoin de son matériau, de son vitrage, de son Uw ou de sa couleur :"
        " relisez son article, puis demandez"
    ),
    "Its text prices it apart from the base offer: check before adding it to the base price."
    " Click for the source": (
        "Son texte le chiffre à part de l'offre de base : vérifiez avant de l'ajouter au prix"
        " de base. Cliquez pour la source"
    ),
    "priced apart": "chiffré à part",
    "The item's DPGF lines give other sizes": (
        "Les lignes DPGF de l'ouvrage donnent d'autres dimensions"
    ),
    "A DPGF line of the item gives the same size": (
        "Une ligne DPGF de l'ouvrage donne la même dimension"
    ),
    "Given by the item's DPGF line: the CCTP gives it no size": (
        "Donnée par la ligne DPGF de l'ouvrage : le CCTP ne lui donne aucune dimension"
    ),
    "Click for the source": "Cliquez pour la source",
    "As the CCTP writes it: its parts are added up, check what they are": (
        "Telle que le CCTP l'écrit : ses parties sont additionnées, vérifiez ce qu'elles sont"
    ),
    "size": "dimension",
    "New line, Enter to add": "Nouvelle ligne, Entrée pour ajouter",
    "Thinking…": "Réflexion…",
    "{n} steps": "{n} étapes",
    "Check": "Vérifier",
    "Required": "Exigé",
    "Offered": "Proposé",
    "Verdict": "Verdict",
    "Nothing to compare: fill in some performances.": (
        "Rien à comparer : renseignez quelques performances."
    ),
    "Draft questions for the project owner, in French, ready to paste into a request for"
    " clarification.": (
        "Questions proposées au maître d'ouvrage, prêtes à coller dans une demande de précisions."
    ),
    "missing": "manquante",
    "conflict": "conflit",
    "No missing or conflicting requirement detected.": (
        "Aucune exigence manquante ou contradictoire détectée."
    ),
    "Document": "Document",
    "Lot": "Lot",
    "Section": "Section",
    "Passage": "Passage",
    "Requirement": "Exigence",
    "Standard": "Norme",
    "Certification": "Certification",
    "Topic": "Thème",
    "model: {llm} · embeddings: {embeddings} · v{version}": (
        "modèle : {llm} · embeddings : {embeddings} · v{version}"
    ),
    "Tender text is sent to {where}": "Le texte du marché est envoyé à {where}",
    "The model or the embeddings run outside this computer's network: each analysis and each"
    " question sends tender text there.": (
        "Le modèle ou les embeddings tournent hors du réseau de cet ordinateur : chaque analyse"
        " et chaque question y envoie du texte du marché."
    ),
    "Its text will be sent to {where}": "Son texte sera envoyé à {where}",
}


# The firm's hand-over sheet: its page, workbook sheets, observations and reasons to check.
_HANDOVER = {
    "Hand-over sheet": "Fiche de transmission",
    "The firm's hand-over sheet, its proposed column drafted: to read, correct and print": (
        "La fiche de transmission de l'entreprise, sa colonne proposée pré-remplie : à lire,"
        " corriger et imprimer"
    ),
    "Hand-over": "Transmission",
    "Hand-over sources": "Sources transmission",
    "Mark": "Repère",
    "Observations (draft)": "Observations (brouillon)",
    "Nothing found to note.": "Rien de relevé.",
    "Sources of the proposed column": "Sources de la colonne proposée",
    "Draft from {filename}: the {role} column is proposed by the tool, to correct. Marks with ?"
    " are to check; each number leads to its sources.": (
        "Brouillon d'après {filename} : la colonne {role} est proposée par l'outil, à corriger."
        " Les repères marqués ? sont à vérifier ; chaque numéro renvoie à ses sources."
    ),
    "Priced apart: {item}: {why}": "Chiffré à part : {item} : {why}",
    "Other trade (out of the lot?): {heading}": "Autre lot (hors lot ?) : {heading}",
    "Existing joinery removed, kept or fitted: {heading}": (
        "Menuiseries existantes déposées, conservées ou reprises : {heading}"
    ),
    "To ask: {question}": "À demander : {question}",
    "CCTP and DPGF sizes differ: {item}": "Dimensions différentes entre CCTP et DPGF : {item}",
    "{n} DPGF lines price no item of the CCTP": (
        "{n} lignes du DPGF ne chiffrent aucun ouvrage du CCTP"
    ),
    "several lines of this list are ticked: keep one": (
        "plusieurs lignes de cette liste sont cochées : n'en garder qu'une"
    ),
    "the tender gives several values: say which holds": (
        "le marché donne plusieurs valeurs : dire laquelle retenir"
    ),
    "the tender mentions it: read the passages and answer": (
        "le marché en parle : lire les passages et répondre"
    ),
    "summed from the DPGF lines linked to the items: check": (
        "somme des lignes du DPGF liées aux ouvrages : à vérifier"
    ),
    "offered to check": "proposé à vérifier",
}


def _typeset(text: str) -> str:
    """French spacing: a non-breaking space before a colon, semicolon, question or
    exclamation mark, so that it never starts a line."""
    for mark in ":;?!":
        text = text.replace(f" {mark}", f"\u00a0{mark}")
    return text


# The new web interface (web/src), read by tests/test_i18n.py.
_UI = {
    "Close the source": "Fermer la source",
    "Open the page at full size": "Ouvrir la page en grand",
    "Page {n} of the CCTP, the passage marked": "Page {n} du CCTP, le passage surligné",
    "The passage": "Le passage",
    "The passage could not be loaded.": "Le passage n'a pas pu être chargé.",
    "Add a line to {item}, {row}": "Ajouter une ligne à {item}, {row}",
    "Cancel": "Annuler",
    "Corrected and taken into the recap.": "Corrigée et reprise dans le récap.",
    "Enter to save, Escape to cancel": "Entrée pour enregistrer, Échap pour annuler",
    "Every line to check has been read.": "Toutes les lignes à vérifier ont été lues.",
    "Go to the recap": "Aller au récap",
    "Leave out": "Écarter",
    "Left out of the recap.": "Écartée du récap.",
    "Loading…": "Chargement…",
    "Move": "Se déplacer",
    "New line": "Nouvelle ligne",
    "Recap table": "Tableau du récap",
    "Save": "Enregistrer",
    "Take": "Reprendre",
    "Taken into the recap.": "Reprise dans le récap.",
    "Taking it takes it on {n} item.": "La reprendre la reprend sur {n} ouvrage.",
    "Taking it takes it on {n} items.": "La reprendre la reprend sur {n} ouvrages.",
    "The line as it should read": "La ligne telle qu'elle doit se lire",
    "Undo": "Annuler",
    "Undone.": "Annulé.",
    "What the line gives": "Ce que donne la ligne",
    "p. {n}": "p. {n}",
    "{n} line the rules are least sure of. Take it as read, correct it or leave it out.": (
        "{n} ligne dont les règles sont le moins sûres. Reprenez-la telle quelle, corrigez-la"
        " ou écartez-la."
    ),
    "{n} lines the rules are least sure of. Take each as read, correct it or leave it out.": (
        "{n} lignes dont les règles sont le moins sûres. Reprenez chacune telle quelle,"
        " corrigez-la ou écartez-la."
    ),
    "Add the DPGF": "Ajouter le DPGF",
    "An Excel file (.xlsx or .xls), or drop it on the page. Its priced lines go into the recap.": (
        "Un fichier Excel (.xlsx ou .xls), ou déposez-le sur la page. Ses lignes chiffrées vont "
        "dans le récap."
    ),
    "Drop the DPGF to add it to this tender": "Déposez le DPGF pour l'ajouter à cet appel d'offres",
    "Keep": "Garder",
    "Not read": "Non lu",
    "One column per joinery item, with the DPGF's priced lines": (
        "Une colonne par ouvrage de menuiserie, avec les lignes chiffrées du DPGF"
    ),
    "Only the DPGF, as an Excel file, can be added to a tender for now.": (
        "Pour l'instant, seul le DPGF, en fichier Excel, peut être ajouté à un appel d'offres."
    ),
    "Reading the DPGF…": "Lecture du DPGF…",
    "Remove the DPGF": "Retirer le DPGF",
    "{n} priced line read": "{n} ligne chiffrée lue",
    "{n} priced lines read": "{n} lignes chiffrées lues",
    "{n} value read": "{n} valeur lue",
    "{n} values read": "{n} valeurs lues",
    "About this analysis": "À propos de cette analyse",
    "New tender": "Nouvel appel d'offres",
    "Start one from the CCTP of a joinery lot: each value read comes with the passage it comes from.": (
        "Commencez par le CCTP d'un lot menuiseries : chaque valeur lue vient avec le passage d'où elle sort."
    ),
    "Added": "Ajoutée",
    "Added by": "Ajouté par",
    "Added on": "Ajouté le",
    "Administrator on this server": "Administrateur sur ce serveur",
    "All values": "Toutes les valeurs",
    "All values (.xlsx)": "Toutes les valeurs (.xlsx)",
    "Already analysed": "Déjà analysé",
    "Analysed": "Analysé",
    "Analysing": "Analyse en cours",
    "Ask this server's administrator for it. It stays in this browser until you sign out.": (
        "Demandez-la à l'administrateur de ce serveur. Elle reste dans ce navigateur "
        "jusqu'à la déconnexion."
    ),
    "Corrected": "Corrigée",
    "Dismiss": "Masquer",
    "Drop to analyse": "Déposez pour analyser",
    "Every value read, with its source": "Chaque valeur lue, avec sa source",
    "Export": "Exporter",
    "Fields covered": "Champs couverts",
    "For another tool": "Pour un autre outil",
    "Kept": "Gardée",
    "Language": "Langue",
    "Member on this server": "Membre sur ce serveur",
    "No tender yet.": "Aucun appel d'offres pour l'instant.",
    "Not recorded": "Non noté",
    "Nothing left to check": "Plus rien à vérifier",
    "Open": "Ouvrir",
    "Pick a value to see the passage it comes from, on its page.": (
        "Choisissez une valeur pour voir le passage d'où elle sort, sur sa page."
    ),
    "Read by": "Lu par",
    "Recap (.xlsx)": "Récap (.xlsx)",
    "Removed": "Retirée",
    "Resize the source pane": "Redimensionner le volet source",
    "Rules": "Règles",
    "Sending": "Envoi",
    "Settings": "Réglages",
    "Sign in": "Se connecter",
    "Signed in": "Connecté",
    "Signing in…": "Connexion…",
    "Skip to content": "Aller au contenu",
    "State": "État",
    "Steps": "Étapes",
    "Tender": "Appel d'offres",
    "Tender reading": "Lecture d'appels d'offres",
    "For pricing exterior joinery lots": "Pour chiffrer les lots de menuiserie extérieure",
    "Tenders": "Appels d'offres",
    "The analysis failed": "L'analyse a échoué",
    "The firm's sheet, ready to print": "La fiche de l'entreprise, prête à imprimer",
    "The server cannot be reached": "Le serveur ne répond pas",
    "This key is not valid on this server": "Cette clé n'est pas valable sur ce serveur",
    "Values": "Valeurs",
    "Values read": "Valeurs lues",
    "Version": "Version",
    "Waiting": "En attente",
    "Where you are": "Où vous êtes",
    "Your key": "Votre clé",
    "read on {date} at {time}": "lu le {date} à {time}",
    "the rules": "les règles",
    "values": "valeurs",
    "{kept} kept, {fixed} corrected, {removed} removed, {check} to check, out of {total}": (
        "{kept} gardées, {fixed} corrigées, {removed} retirées, {check} à vérifier, sur {total}"
    ),
    "{n} line in the recap": "{n} ligne dans le récap",
    "{n} line to check": "{n} ligne à vérifier",
    "{n} lines in the recap": "{n} lignes dans le récap",
    "{n} tender": "{n} appel d'offres",
    "{n} tenders": "{n} appels d'offres",
    "Actions": "Actions",
    "Add": "Ajouter",
    "Administrator": "Administrateur",
    "Administrator (also deletes tenders and manages people)": (
        "Administrateur (supprime aussi des appels d'offres et gère les personnes)"
    ),
    "Can sign in": "Peut se connecter",
    "Copy": "Copier",
    "Delete": "Supprimer",
    "Delete this tender, its files and its review, for good?": (
        "Supprimer définitivement cet appel d'offres, ses fichiers et sa relecture ?"
    ),
    "Delete {name}": "Supprimer {name}",
    "Each person signs in with a key of their own; what they add and change carries their name.": (
        "Chacun se connecte avec sa propre clé ; ce qu'il ajoute et modifie porte son nom."
    ),
    "For the Labs tabs, kept for one release": "Pour les onglets Labs, gardée une version",
    "Give a key again": "Redonner une clé",
    "Give it to them now: it is shown this once and cannot be found again.": (
        "Transmettez-la maintenant : elle n'est affichée qu'une fois et ne pourra pas être "
        "retrouvée."
    ),
    "Key stopped on {date}": "Clé arrêtée le {date}",
    "Member": "Membre",
    "New key": "Nouvelle clé",
    "Only an administrator manages who may sign in.": (
        "Seul un administrateur gère qui peut se connecter."
    ),
    "People": "Personnes",
    "Role": "Rôle",
    "Stop the key": "Arrêter la clé",
    "Stop {name}'s key now?": "Arrêter la clé de {name} maintenant ?",
    "Who may sign in, and their keys": "Qui peut se connecter, et leurs clés",
    "you": "vous",
    "{name}'s key": "Clé de {name}",
    "only an administrator manages people": "seul un administrateur gère les personnes",
    "you cannot revoke your own key": "vous ne pouvez pas arrêter votre propre clé",
    "Acoustic studies": "Études acoustiques",
    "Asbestos surveys": "Repérages amiante",
    "Consultation rules": "Règlement de la consultation",
    "Contract terms (CCAP)": "Clauses administratives (CCAP)",
    "Drop the tender's whole folder (DCE) or its zip anywhere on this page: its files are sorted by kind, and the joinery lot's CCTP and DPGF are read. A CCTP alone works too (PDF, DOCX, TXT or MD).": (
        "Déposez le dossier complet de l'appel d'offres (DCE) ou son zip n'importe où sur "
        "cette page : ses fichiers sont classés par type, et le CCTP et le DPGF du lot "
        "menuiseries sont lus. Un CCTP seul fonctionne aussi (PDF, DOCX, TXT ou MD)."
    ),
    "Forms to fill": "Formulaires à remplir",
    "From a folder": "Depuis un dossier",
    "Lead surveys": "Constats plomb",
    "Not sorted": "Non classés",
    "Other lots' CCTPs": "CCTP des autres lots",
    "Other lots' price breakdowns": "DPGF des autres lots",
    "Other surveys and diagnostics": "Autres diagnostics et relevés",
    "Photos": "Photos",
    "Plans": "Plans",
    "Schedule": "Planning",
    "Sending the folder": "Envoi du dossier",
    "Site safety (PGC)": "Sécurité du chantier (PGC)",
    "Tender folder": "Dossier de l'appel d'offres",
    "Tender form (AE)": "Acte d'engagement (AE)",
    "Thermal studies": "Études thermiques",
    "{n} file": "{n} fichier",
    "{n} files": "{n} fichiers",
    "no CCTP found in the folder: pick the file that holds it": (
        "aucun CCTP trouvé dans le dossier : choisissez le fichier qui le contient"
    ),
    "the folder holds several CCTPs and none names the joinery lot: pick one": (
        "le dossier contient plusieurs CCTP et aucun ne nomme le lot menuiseries : choisissez-en un"
    ),
    "Copied": "Copié",
    # asbestos page finder (1A.4)
    "Asbestos": "Amiante",
    "{n} survey read": "{n} repérage lu",
    "{n} surveys read": "{n} repérages lus",
    "{n} page on joinery materials": "{n} page sur des matériaux de menuiserie",
    "{n} pages on joinery materials": "{n} pages sur des matériaux de menuiserie",
    "Looking through the surveys…": "Lecture des repérages…",
    "In {file}, page {pages} gives no text to trust (an image or a font that cannot be read). Read it by hand.": "Dans {file}, la page {pages} ne donne pas de texte fiable (une image ou une police illisible). Lisez-la vous-même.",
    "In {file}, pages {pages} give no text to trust (images or a font that cannot be read). Read them by hand.": "Dans {file}, les pages {pages} ne donnent pas de texte fiable (des images ou une police illisible). Lisez-les vous-même.",
    "This tender started from its CCTP alone. Add it again from its whole folder to look through its surveys.": "Cet appel d'offres a été créé à partir de son seul CCTP. Ajoutez-le à nouveau avec tout son dossier pour parcourir ses repérages.",
    "The folder holds no asbestos survey. Ask for it before pricing work on existing frames.": "Le dossier ne contient aucun repérage amiante. Demandez-le avant de chiffrer des travaux sur les menuiseries existantes.",
    "No text could be read in: {files}. Read them by hand.": "Aucun texte n'a pu être lu dans : {files}. Lisez-les vous-même.",
    "No page found that names a joinery material with asbestos. This is no proof there is none: read the conclusions.": "Aucune page trouvée qui cite un matériau de menuiserie contenant de l'amiante. Ce n'est pas une preuve d'absence : lisez les conclusions.",
    "Joinery materials with asbestos found": "Matériaux de menuiserie où de l'amiante a été trouvé",
    "Conclusions": "Conclusions",
    # go/no-go summary (1A.6)
    "Summary": "Synthèse",
    "What decides whether to answer, each fact with its passage and page. The other steps hold the rest.": (
        "Ce qui décide de répondre ou non, chaque point avec son passage et sa page. Les "
        "autres étapes donnent le reste."
    ),
    "Print": "Imprimer",
    "Gathering what each document gives…": "Rassemblement de ce que donne chaque pièce…",
    "The CCTP is still being read: this page fills in as it ends.": (
        "Le CCTP est encore en lecture : cette page se complète à la fin."
    ),
    "The consultation rules and contract are still being read.": (
        "Le règlement de la consultation et le contrat sont encore en lecture."
    ),
    "The asbestos surveys are still being read; the rest is here.": (
        "Les repérages amiante sont encore en lecture ; le reste est là."
    ),
    "This tender started from its CCTP alone. Add it again from its whole folder to read its consultation rules, contract and surveys.": (
        "Cet appel d'offres a été créé à partir de son seul CCTP. Ajoutez-le à nouveau avec "
        "tout son dossier pour lire son règlement, son contrat et ses repérages."
    ),
    "The lot": "Le lot",
    "Place of the works": "Lieu d'exécution",
    "Frame materials": "Matériaux des menuiseries",
    "aluminium": "aluminium",
    "wood": "bois",
    "steel": "acier",
    "mixed materials": "mixte",
    "Joinery to supply": "Menuiseries à fournir",
    "in the CCTP": "dans le CCTP",
    "priced in the DPGF": "chiffrées dans la DPGF",
    "{n} type": "{n} type",
    "{n} types": "{n} types",
    "{n} window type": "{n} type de fenêtre",
    "{n} window types": "{n} types de fenêtres",
    "{n} window": "{n} fenêtre",
    "{n} windows": "{n} fenêtres",
    "{n} door type": "{n} type de porte",
    "{n} door types": "{n} types de portes",
    "{n} door": "{n} porte",
    "{n} doors": "{n} portes",
    "{n} glazed wall type": "{n} type d'ensemble vitré",
    "{n} glazed wall types": "{n} types d'ensembles vitrés",
    "{n} glazed wall": "{n} ensemble vitré",
    "{n} glazed walls": "{n} ensembles vitrés",
    "{n} shutter type": "{n} type de volet",
    "{n} shutter types": "{n} types de volets",
    "{n} shutter": "{n} volet",
    "{n} shutters": "{n} volets",
    "{n} of the DPGF's {m} lines give no quantity: they are to measure.": (
        "{n} des {m} lignes de la DPGF ne donnent pas de quantité : elles sont à métrer."
    ),
    "See the recap": "Voir le récap",
    "The CCTP names no frame material and no joinery item that could be read.": (
        "Le CCTP ne nomme aucun matériau ni aucune menuiserie qui ait pu être lu."
    ),
    "Dates": "Dates",
    "{answer}, on {date}": "{answer}, le {date}",
    "in {n} day": "dans {n} jour",
    "in {n} days": "dans {n} jours",
    "today": "aujourd'hui",
    # the company's drop rules on the summary
    "{n} drop reason": "{n} motif d'abandon",
    "{n} drop reasons": "{n} motifs d'abandon",
    "The company's drop rules": "Règles d'abandon de l'entreprise",
    "Drop reason": "Motif d'abandon",
    "Still being read": "En cours de lecture",
    "Not checked": "Non vérifié",
    "Rule met": "Règle respectée",
    "department {n}": "département {n}",
    "{n} day left": "{n} jour restant",
    "{n} days left": "{n} jours restants",
    "{n} item type": "{n} type de menuiserie",
    "{n} item types": "{n} types de menuiserie",
    "{n} unit": "{n} unité",
    "{n} units": "{n} unités",
    "{n} survey page on the joinery": "{n} page de repérage sur les menuiseries",
    "{n} survey pages on the joinery": "{n} pages de repérage sur les menuiseries",
    "No frame material was found.": "Aucun matériau de menuiserie n'a été trouvé.",
    "No place of works was found.": "Aucun lieu d'exécution n'a été trouvé.",
    "The place gives no postcode.": "Le lieu ne donne pas de code postal.",
    "No offer deadline was found.": "Aucune date limite de remise des offres n'a été trouvée.",
    "The deadline gives no year.": "La date limite ne donne pas l'année.",
    "No joinery item was found.": "Aucune menuiserie n'a été trouvée.",
    "The DPGF counts no units.": "La DPGF ne compte pas d'unités.",
    "Some items have no quantity in the DPGF: the units read are too few to judge.": (
        "Des menuiseries n'ont pas de quantité dans la DPGF : les unités lues sont trop "
        "peu nombreuses pour juger."
    ),
    "The CCTP names it, but no item to supply is made of it: read the passage.": (
        "Le CCTP le cite, mais aucune menuiserie à fournir n'en est faite : lire le passage."
    ),
    "The folder holds no asbestos survey: ask for one.": (
        "Le dossier ne contient aucun repérage amiante : le demander."
    ),
    "No survey page on the joinery was found. Zeal never says there is no asbestos: read the surveys.": (
        "Aucune page de repérage sur les menuiseries n'a été trouvée. Zeal ne dit jamais "
        "qu'il n'y a pas d'amiante : lire les repérages."
    ),
    "No delay penalty was found.": "Aucune pénalité de retard n'a été trouvée.",
    "No site visit clause was found.": "Aucune clause de visite n'a été trouvée.",
    "No qualification asked was found.": "Aucune qualification demandée n'a été trouvée.",
    "mandatory visit": "visite obligatoire",
    "not held: {codes}": "non détenue : {codes}",
    "Assumed rules: guesses the company has not confirmed yet.": (
        "Règles supposées : hypothèses que l'entreprise n'a pas encore confirmées."
    ),
    "The penalty is not given in the unit the rule sets.": (
        "La pénalité n'est pas donnée dans l'unité que fixe la règle."
    ),
    "closed {n} day ago": "close depuis {n} jour",
    "closed {n} days ago": "close depuis {n} jours",
    "The documents give {n} other answer: ": "Les pièces donnent {n} autre réponse : ",
    "The documents give {n} other answers: ": "Les pièces donnent {n} autres réponses : ",
    "see Rules and contract": "voir Règlement et contrat",
    "The folder holds no consultation rules (RC), contract terms (CCAP) or form of agreement (AE) that could be read.": (
        "Le dossier ne contient ni règlement de la consultation (RC), ni CCAP, ni acte "
        "d'engagement (AE) qui ait pu être lu."
    ),
    "Answering and contract": "Réponse et contrat",
    "Asbestos and lead": "Amiante et plomb",
    "Asbestos survey": "Repérage amiante",
    "None in the folder": "Aucun dans le dossier",
    "Ask for it before pricing work on existing frames.": (
        "Demandez-le avant de chiffrer des travaux sur les menuiseries existantes."
    ),
    "{n} page to read": "{n} page à lire",
    "{n} pages to read": "{n} pages à lire",
    "See every page in Asbestos": "Voir toutes les pages dans Amiante",
    "No page found": "Aucune page trouvée",
    "This is no proof there is none: read the conclusions.": (
        "Ce n'est pas une preuve d'absence : lisez les conclusions."
    ),
    "See the surveys' pages in Asbestos": "Voir les pages des repérages dans Amiante",
    "Survey pages not read": "Pages de repérage non lues",
    "{file}: no text could be read": "{file} : aucun texte n'a pu être lu",
    "{file}: pages {pages}": "{file} : pages {pages}",
    "{file}: page {pages}": "{file} : page {pages}",
    "{file}: page {pages} of {n}": "{file} : page {pages} sur {n}",
    "{n} of the DPGF's {m} lines gives no quantity: it is to measure.": (
        "{n} des {m} lignes de la DPGF ne donne pas de quantité : elle est à métrer."
    ),
    "Read them by hand.": "Lisez-les vous-même.",
    "Lead survey": "Repérage plomb",
    "The folder": "Le dossier",
    "Not in the folder": "Absent du dossier",
    "Not given": "Non fourni",
    "Not read: only a DPGF in Excel is read.": "Non lue : seule une DPGF Excel est lue.",
    "Studies": "Études",
    "No thermal or acoustic study in the folder": "Aucune étude thermique ou acoustique dans le dossier",
    "{n} plan": "{n} plan",
    "{n} plans": "{n} plans",
    "{n} piece is given again in a later issue: the latest is read.": (
        "{n} pièce est redonnée dans une version plus récente : la dernière est lue."
    ),
    "{n} pieces are given again in a later issue: the latest are read.": (
        "{n} pièces sont redonnées dans une version plus récente : les dernières sont lues."
    ),
    "Pages with no text": "Pages sans texte",
    "{file}: all {n} pages are images": "{file} : les {n} pages sont des images",
    "{file}: pages {pages} of {n}": "{file} : pages {pages} sur {n}",
    "They are read by OCR, which can misread: check what was read from them.": (
        "Elles sont lues par OCR, qui peut se tromper : vérifiez ce qui en a été lu."
    ),
    "They are not read here: read them by hand.": "Elles ne sont pas lues ici : lisez-les vous-même.",
    # rules and contract (1A.3)
    "Rules and contract": "Règlement et contrat",
    "(for another lot)": "(pour un autre lot)",
    "(earlier issue)": "(version antérieure)",
    "Joinery lot": "Lot menuiseries",
    "Lot {n}: {title}": "Lot {n} : {title}",
    "Award criteria": "Critères d'attribution",
    "Delay penalty": "Pénalité de retard",
    "Offers due": "Remise des offres",
    "Offers valid for": "Validité des offres",
    "Optional extras (PSE)": "Prestations supplémentaires éventuelles (PSE)",
    "Preparation period": "Période de préparation",
    "Price form": "Forme des prix",
    "Qualifications asked": "Qualifications demandées",
    "Retention": "Retenue de garantie",
    "Site visit": "Visite du site",
    "Variants": "Variantes",
    "Works duration": "Délai d'exécution",
    "No text could be read in: {files}. Check them by hand.": "Aucun texte n'a pu être lu dans : {files}. À vérifier à la main.",
    "Not found in the documents read: {fields}.": "Non trouvé dans les pièces lues : {fields}.",
    "Reading the consultation rules and the contract…": "Lecture du règlement de la consultation et du contrat…",
    "The documents give more than one answer: check which applies.": "Les pièces donnent plusieurs réponses : vérifier laquelle s'applique.",
    "The folder holds no consultation rules (RC), contract terms (CCAP) or form of agreement (AE).": "Le dossier ne contient ni règlement de la consultation (RC), ni CCAP, ni acte d'engagement (AE).",
    "This tender started from its CCTP alone. Add it again from its whole folder to read its consultation rules and contract.": "Cet appel d'offres a été créé à partir de son seul CCTP. Ajoutez-le à nouveau depuis son dossier complet pour lire son règlement et son contrat.",
    "allowed": "autorisées",
    "not allowed": "non autorisées",
    "firm": "fermes",
    "firm, updatable": "fermes, actualisables",
    "revisable": "révisables",
    "mandatory": "obligatoire",
    "optional": "facultative",
    "none": "aucune",
    "yes, see the passage": "oui, voir le passage",
    "page {n}": "page {n}",
    "{n} day": "{n} jour",
    "{n} days": "{n} jours",
    "{n} week": "{n} semaine",
    "{n} weeks": "{n} semaines",
    "{n} month": "{n} mois",
    "{n} months": "{n} mois",
    "{n} € per day": "{n} € par jour",
    "{n} of the price per day": "{n} du prix par jour",
    "{n} term found": "{n} point trouvé",
    "{n} terms found": "{n} points trouvés",
    "{n} document read": "{n} pièce lue",
    "{n} documents read": "{n} pièces lues",
    "Previous interface": "Interface précédente",
    "Copy the questions": "Copier les questions",
    "No hand-over sheet is set for this office. Its administrator adds the firm's sheet in the settings (ZEAL_RECAP_TEMPLATE); until then, the recap is the sheet to hand over.": (
        "Aucune fiche de transmission n'est définie pour ce bureau. Son administrateur ajoute "
        "la fiche de l'entreprise dans les réglages (ZEAL_RECAP_TEMPLATE) ; d'ici là, le récap "
        "est la fiche à transmettre."
    ),
    "No value matches.": "Aucune valeur ne correspond.",
    "Not said in the tender": "Non précisé dans l'appel d'offres",
    "Nothing to note from the recap.": "Rien à signaler d'après le récap.",
    "Open the recap": "Ouvrir le récap",
    "Print the sheet": "Imprimer la fiche",
    "Search the values": "Chercher dans les valeurs",
    "The recap raises no question.": "Le récap ne soulève aucune question.",
    "To change a mark, change its line in the recap.": (
        "Pour changer une marque, changez sa ligne dans le récap."
    ),
    "Values that disagree": "Valeurs contradictoires",
    "does not look like a valid value": "ne ressemble pas à une valeur valide",
    "draft": "brouillon",
    "for you": "à vous",
    "quote not found word for word": "citation non retrouvée mot pour mot",
    "to fill": "à remplir",
    "{form}, column {role} drafted from the recap": "{form}, colonne {role} préremplie d'après le récap",
    "{n} for you to fill": "{n} à remplir par vous",
    "{n} row filled": "{n} ligne remplie",
    "{n} rows filled": "{n} lignes remplies",
    "{n} shown": "{n} affichées",
    "{n} thing it never says": "{n} point non précisé",
    "{n} things it never says": "{n} points non précisés",
    "{n} to check": "{n} à vérifier",
    "{n} value read in the CCTP": "{n} valeur lue dans le CCTP",
    "{n} value the tender gives twice": "{n} valeur donnée deux fois",
    "{n} values read in the CCTP": "{n} valeurs lues dans le CCTP",
    "{n} values the tender gives twice": "{n} valeurs données deux fois",
}

_TABLES = (
    _FIELDS,
    _SECTIONS,
    _KINDS,
    _WORKBOOK,
    _NOTES,
    _QUESTIONS,
    _PROGRESS,
    _ERRORS,
    _APP,
    _HANDOVER,
    _UI,
)
FRENCH: dict[str, str] = {
    english: _typeset(french) for table in _TABLES for english, french in table.items()
}
# The texts the code composes from a template, then reads back to put in French: notes,
# progress messages, product checks, a DPGF line's doubt and row, refusals.
COMPOSED = frozenset(
    text for table in (_NOTES, _PROGRESS, _ERRORS) for text in table if "{" in text
) | {
    "row {row}",
    "≈ row {row}",
    "written {written}",
}
