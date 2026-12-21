import streamlit as st
import sqlite3
import re
from datetime import date, time, datetime
from pathlib import Path

st.set_page_config(
    page_title="MEDI-DATA",
    page_icon="🏥",
    layout="wide"
)

# DATABASE
DB_NAME = str(Path(__file__).resolve().parent / "medidata.db")


def get_connection():
    return sqlite3.connect(DB_NAME)


def init_database():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS patients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nom TEXT NOT NULL,
            prenom TEXT NOT NULL,
            date_naissance TEXT,
            sexe TEXT,
            telephone TEXT,
            adresse TEXT,
            groupe_sanguin TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS consultations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER NOT NULL,
            consultation_date TEXT,
            motif TEXT,
            symptomes TEXT,
            diagnostic TEXT,
            traitement TEXT,
            notes TEXT,
            FOREIGN KEY(patient_id) REFERENCES patients(id)
        )
    """)

    cursor.execute("PRAGMA table_info(patients)")
    columns = [column[1] for column in cursor.fetchall()]

    if "actif" not in columns:
        cursor.execute("""
            ALTER TABLE patients
            ADD COLUMN actif INTEGER NOT NULL DEFAULT 1
        """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS rendez_vous (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER NOT NULL,
            date_rendez_vous TEXT NOT NULL,
            heure TEXT,
            motif TEXT,
            statut TEXT DEFAULT 'En attente',
            notes TEXT,
            FOREIGN KEY(patient_id) REFERENCES patients(id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS journal_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date_heure TEXT NOT NULL,
            operateur TEXT,
            action TEXT NOT NULL,
            table_cible TEXT NOT NULL,
            enregistrement_id INTEGER,
            details TEXT
        )
    """)

    conn.commit()
    conn.close()


def log_action(action, table_cible, enregistrement_id, details=""):
    """Journal d'audit : qui a fait quoi, sur quoi et quand."""
    operateur = (st.session_state.get("operateur") or "").strip()

    conn = get_connection()
    conn.execute("""
        INSERT INTO journal_audit
        (date_heure, operateur, action, table_cible,
         enregistrement_id, details)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        operateur or "Non renseigné",
        action,
        table_cible,
        enregistrement_id,
        details
    ))
    conn.commit()
    conn.close()


init_database()


# CONTRÔLES DE SAISIE (prévention des erreurs de saisie)
NAME_PATTERN = re.compile(r"^[^\W\d_]+(?:[ '\-][^\W\d_]+)*$")
DEFAULT_BIRTH_DATE = date(2000, 1, 1)

SEXE_OPTIONS = ["Femme", "Homme"]
BLOOD_OPTIONS = [
    "Non renseigné", "A+", "A-", "B+", "B-",
    "AB+", "AB-", "O+", "O-"
]


def clean_text(value):
    """Supprime les espaces en trop (début, fin et doubles espaces)."""
    return " ".join((value or "").split())


def parse_date(value):
    try:
        return date.fromisoformat(value) if value else None
    except (ValueError, TypeError):
        return None


def valid_name(value):
    return bool(NAME_PATTERN.match(value))


def valid_phone(value):
    """Téléphone facultatif ; s'il est saisi : chiffres, espaces, + - . ( )
    et entre 8 et 15 chiffres."""
    if not value:
        return True
    if not re.fullmatch(r"\+?[\d\s.\-()]+", value):
        return False
    digits = re.sub(r"\D", "", value)
    return 8 <= len(digits) <= 15


def validate_patient(nom, prenom, date_naissance, telephone):
    errors = []

    if not nom:
        errors.append("Le nom est obligatoire.")
    elif not valid_name(nom):
        errors.append(
            "Le nom contient des caractères non autorisés "
            "(chiffres ou symboles). Lettres, espaces, apostrophes "
            "et tirets uniquement."
        )

    if not prenom:
        errors.append("Le prénom est obligatoire.")
    elif not valid_name(prenom):
        errors.append(
            "Le prénom contient des caractères non autorisés "
            "(chiffres ou symboles). Lettres, espaces, apostrophes "
            "et tirets uniquement."
        )

    if date_naissance > date.today():
        errors.append("La date de naissance ne peut pas être dans le futur.")
    elif date_naissance < date(1900, 1, 1):
        errors.append("La date de naissance est invraisemblable (avant 1900).")

    if not valid_phone(telephone):
        errors.append(
            "Numéro de téléphone invalide : 8 à 15 chiffres, "
            "avec éventuellement +, espaces, points ou tirets."
        )

    return errors


def find_duplicate_patients(nom, prenom, date_naissance, exclude_id=None):
    """Patients ayant le même nom + prénom + date de naissance
    (comparaison insensible à la casse)."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT id, nom, prenom, date_naissance, actif
        FROM patients
        WHERE date_naissance = ?
    """, (str(date_naissance),)).fetchall()
    conn.close()

    return [
        r for r in rows
        if r[0] != exclude_id
        and clean_text(r[1]).casefold() == nom.casefold()
        and clean_text(r[2]).casefold() == prenom.casefold()
    ]


def check_consultation(patient_id, consultation_date, motif,
                       symptomes, diagnostic, traitement,
                       exclude_id=None):
    """Retourne (erreurs bloquantes, avertissements à confirmer)."""
    errors = []
    warnings = []

    if not motif:
        errors.append("Le motif de consultation est obligatoire.")

    if consultation_date > date.today():
        errors.append(
            "La date de consultation ne peut pas être dans le futur."
        )

    conn = get_connection()

    patient = conn.execute(
        "SELECT date_naissance FROM patients WHERE id = ?",
        (patient_id,)
    ).fetchone()

    same_day = conn.execute("""
        SELECT id, motif FROM consultations
        WHERE patient_id = ? AND consultation_date = ? AND id != ?
    """, (
        patient_id, str(consultation_date), exclude_id or -1
    )).fetchall()

    conn.close()

    birth = parse_date(patient[0]) if patient else None
    if birth and consultation_date < birth:
        errors.append(
            "La date de consultation est antérieure à la date de "
            "naissance du patient : vérifiez le patient et la date."
        )

    for other in same_day:
        warnings.append(
            f"Une consultation existe déjà pour ce patient à cette date "
            f"(N° {other[0]}, motif : {other[1] or 'Sans motif'}). "
            f"Risque de doublon."
        )

    if not symptomes:
        warnings.append("Le champ « Symptômes » est vide.")
    if not diagnostic:
        warnings.append("Le champ « Diagnostic » est vide.")
    if not traitement:
        warnings.append("Le champ « Traitement » est vide.")

    return errors, warnings


# INDICATEURS DE SANTÉ PUBLIQUE
AGE_GROUPS = [
    (0, 14, "0-14 ans"),
    (15, 24, "15-24 ans"),
    (25, 44, "25-44 ans"),
    (45, 64, "45-64 ans"),
    (65, 200, "65 ans et +")
]


def compute_age(birth, ref=None):
    ref = ref or date.today()
    return ref.year - birth.year - (
        (ref.month, ref.day) < (birth.month, birth.day)
    )


def age_group(age):
    for low, high, label in AGE_GROUPS:
        if low <= age <= high:
            return label
    return "Inconnu"


# MAIN INTERFACE
st.title("🏥 MEDI-DATA")
st.subheader("Système de gestion des dossiers médicaux")
st.write("Bienvenue dans votre espace de gestion médicale.")

st.sidebar.title("Menu principal")

menu = st.sidebar.radio(
    "Navigation",
    [
        "Accueil",
        "Patients",
        "Dossiers médicaux",
        "Consultations",
        "Rendez-vous",
        "Recherche",
        "Santé publique",
        "Qualité des données",
        "Journal d'audit",
        "Paramètres"
    ]
)

st.sidebar.divider()

st.sidebar.text_input(
    "Opérateur (nom de l'assistant médical)",
    key="operateur",
    help="Ce nom est enregistré dans le journal d'audit "
         "avec chaque action."
)


# HOME - TABLEAU DE BORD
if menu == "Accueil":

    st.markdown("""
        <style>
        .dashboard-header {
            background: linear-gradient(120deg, #123B5D, #167D91);
            padding: 30px;
            border-radius: 18px;
            color: white;
            margin-bottom: 25px;
        }

        .dashboard-header h1 {
            color: white;
            font-size: 32px;
            margin-bottom: 8px;
        }

        .dashboard-header p {
            color: #E4F4F7;
            font-size: 16px;
            margin-bottom: 0;
        }

        .stat-card {
            background: white;
            border: 1px solid #E2EAF0;
            border-radius: 16px;
            padding: 22px;
            box-shadow: 0 3px 12px rgba(0,0,0,0.05);
            min-height: 145px;
        }

        .stat-title {
            color: #607D8B;
            font-size: 15px;
            font-weight: 600;
        }

        .stat-number {
            color: #123B5D;
            font-size: 35px;
            font-weight: bold;
            margin-top: 12px;
        }

        .stat-icon {
            font-size: 25px;
            margin-bottom: 10px;
        }

        .welcome-card {
            background: #EAF5F7;
            border-left: 5px solid #168A91;
            padding: 20px;
            border-radius: 12px;
            margin-top: 25px;
            color: #23485B;
        }
        </style>
    """, unsafe_allow_html=True)

    conn = get_connection()

    total_patients = conn.execute(
        "SELECT COUNT(*) FROM patients WHERE actif = 1"
    ).fetchone()[0]

    total_consultations = conn.execute(
        "SELECT COUNT(*) FROM consultations"
    ).fetchone()[0]

    archived = conn.execute(
        "SELECT COUNT(*) FROM patients WHERE actif = 0"
    ).fetchone()[0]

    total_rendez_vous = conn.execute(
        "SELECT COUNT(*) FROM rendez_vous WHERE statut = 'En attente'"
    ).fetchone()[0]

    conn.close()

    st.markdown("""
        <div class="dashboard-header">
            <h1>🏥 MEDI-DATA</h1>
            <p>Système de gestion des dossiers médicaux</p>
            <p>Bienvenue dans votre espace de gestion médicale.</p>
        </div>
    """, unsafe_allow_html=True)

    st.subheader("📊 Tableau de bord")

    col1, col2, col3, col4 = st.columns(4)

    with col1:
        st.markdown(f"""
            <div class="stat-card">
                <div class="stat-icon">👥</div>
                <div class="stat-title">Patients actifs</div>
                <div class="stat-number">{total_patients}</div>
            </div>
        """, unsafe_allow_html=True)

    with col2:
        st.markdown(f"""
            <div class="stat-card">
                <div class="stat-icon">🩺</div>
                <div class="stat-title">Consultations</div>
                <div class="stat-number">{total_consultations}</div>
            </div>
        """, unsafe_allow_html=True)

    with col3:
        st.markdown(f"""
            <div class="stat-card">
                <div class="stat-icon">📁</div>
                <div class="stat-title">Patients archivés</div>
                <div class="stat-number">{archived}</div>
            </div>
        """, unsafe_allow_html=True)

    with col4:
        st.markdown(f"""
            <div class="stat-card">
                <div class="stat-icon">📅</div>
                <div class="stat-title">Rendez-vous en attente</div>
                <div class="stat-number">{total_rendez_vous}</div>
            </div>
        """, unsafe_allow_html=True)

    st.markdown("""
        <div class="welcome-card">
            <h3>Bienvenue dans MEDI-DATA 👋</h3>
            <p>
                Votre espace de gestion médicale pour organiser
                les patients, les dossiers médicaux,
                les consultations et les rendez-vous.
            </p>
        </div>
    """, unsafe_allow_html=True)


# PATIENTS
elif menu == "Patients":

    st.header("Gestion des patients")

    operation = st.radio(
        "Choisir une opération",
        [
            "Ajouter un patient",
            "Modifier un patient",
            "Supprimer un patient",
            "Restaurer un patient"
        ],
        horizontal=True
    )

    if operation == "Ajouter un patient":

        st.subheader("Ajouter un nouveau patient")

        flash = st.session_state.pop("flash_success", None)
        if flash:
            st.success(flash)

        pending = st.session_state.get("pending_patient")
        draft = st.session_state.get("patient_draft", {})

        if pending is None:

            st.caption(
                "Les champs marqués * sont obligatoires. "
                "Une étape de vérification précède l'enregistrement."
            )

            with st.form("form_patient"):

                col1, col2 = st.columns(2)

                with col1:
                    nom = st.text_input(
                        "Nom *", value=draft.get("nom", "")
                    )
                    prenom = st.text_input(
                        "Prénom *", value=draft.get("prenom", "")
                    )

                    date_naissance = st.date_input(
                        "Date de naissance *",
                        value=draft.get(
                            "date_naissance", DEFAULT_BIRTH_DATE
                        ),
                        min_value=date(1900, 1, 1),
                        max_value=date.today()
                    )

                    sexe = st.selectbox(
                        "Sexe",
                        SEXE_OPTIONS,
                        index=SEXE_OPTIONS.index(
                            draft.get("sexe", "Femme")
                        )
                    )

                with col2:
                    telephone = st.text_input(
                        "Téléphone",
                        value=draft.get("telephone", ""),
                        help="Ex. : 0555 12 34 56 ou +213 555 12 34 56"
                    )
                    adresse = st.text_input(
                        "Adresse", value=draft.get("adresse", "")
                    )

                    groupe_sanguin = st.selectbox(
                        "Groupe sanguin",
                        BLOOD_OPTIONS,
                        index=BLOOD_OPTIONS.index(
                            draft.get("groupe_sanguin", "Non renseigné")
                        )
                    )

                submitted = st.form_submit_button(
                    "Vérifier avant d'enregistrer"
                )

                if submitted:

                    data = {
                        "nom": clean_text(nom),
                        "prenom": clean_text(prenom),
                        "date_naissance": date_naissance,
                        "sexe": sexe,
                        "telephone": clean_text(telephone),
                        "adresse": clean_text(adresse),
                        "groupe_sanguin": groupe_sanguin
                    }

                    st.session_state.patient_draft = data

                    errors = validate_patient(
                        data["nom"], data["prenom"],
                        data["date_naissance"], data["telephone"]
                    )

                    if errors:
                        for error in errors:
                            st.error(error)
                    else:
                        data["duplicates"] = find_duplicate_patients(
                            data["nom"], data["prenom"],
                            data["date_naissance"]
                        )
                        st.session_state.pending_patient = data
                        st.rerun()

        else:

            st.subheader("Vérification avant enregistrement")

            st.info(
                "Relisez chaque information avec le patient "
                "ou son document d'identité avant de confirmer."
            )

            col1, col2 = st.columns(2)

            with col1:
                st.write("**Nom :**", pending["nom"])
                st.write("**Prénom :**", pending["prenom"])
                st.write(
                    "**Date de naissance :**",
                    pending["date_naissance"].strftime("%d/%m/%Y")
                )
                st.write("**Sexe :**", pending["sexe"])

            with col2:
                st.write("**Téléphone :**", pending["telephone"] or "—")
                st.write("**Adresse :**", pending["adresse"] or "—")
                st.write("**Groupe sanguin :**", pending["groupe_sanguin"])

            warnings = []

            for d in pending["duplicates"]:
                statut = "actif" if d[4] == 1 else "archivé"
                warnings.append(
                    f"Un patient avec le même nom, prénom et date de "
                    f"naissance existe déjà (N° {d[0]}, {statut}). "
                    f"Risque de doublon."
                )

            if pending["date_naissance"] == DEFAULT_BIRTH_DATE:
                warnings.append(
                    "La date de naissance est le 01/01/2000, qui est la "
                    "valeur par défaut du formulaire. L'avez-vous bien "
                    "vérifiée ?"
                )

            if not pending["telephone"]:
                warnings.append(
                    "Aucun numéro de téléphone : le patient ne pourra "
                    "pas être joint pour un rendez-vous."
                )

            for warning in warnings:
                st.warning(warning)

            confirmed = True

            if warnings:
                confirmed = st.checkbox(
                    "J'ai vérifié ces points et je souhaite continuer.",
                    key="confirm_patient_warnings"
                )

            col_a, col_b = st.columns(2)

            with col_a:
                if st.button(
                    "✅ Confirmer et enregistrer",
                    type="primary",
                    disabled=not confirmed
                ):

                    conn = get_connection()

                    cur_patient = conn.execute("""
                        INSERT INTO patients
                        (nom, prenom, date_naissance, sexe,
                         telephone, adresse, groupe_sanguin)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (
                        pending["nom"],
                        pending["prenom"],
                        str(pending["date_naissance"]),
                        pending["sexe"],
                        pending["telephone"],
                        pending["adresse"],
                        pending["groupe_sanguin"]
                    ))

                    conn.commit()
                    conn.close()

                    log_action(
                        "CRÉATION", "patients", cur_patient.lastrowid,
                        f"{pending['nom']} {pending['prenom']}, "
                        f"né(e) le {pending['date_naissance']}"
                    )
                    st.session_state.pop("pending_patient", None)
                    st.session_state.pop("patient_draft", None)
                    st.session_state.flash_success = (
                        "Patient enregistré avec succès."
                    )
                    st.rerun()

            with col_b:
                if st.button("✏️ Corriger les informations"):
                    st.session_state.pop("pending_patient", None)
                    st.rerun()

    elif operation == "Modifier un patient":

        st.subheader("Modifier les informations d'un patient")

        conn = get_connection()

        patients = conn.execute("""
            SELECT id, nom, prenom
            FROM patients
            WHERE actif = 1
            ORDER BY nom, prenom
        """).fetchall()

        conn.close()

        if patients:

            choices = {
                f"{p[1]} {p[2]} (N° {p[0]})": p[0]
                for p in patients
            }

            selected = st.selectbox(
                "Sélectionner le patient",
                list(choices.keys()),
                key="modify_select"
            )

            patient_id = choices[selected]

            conn = get_connection()

            patient = conn.execute("""
                SELECT nom, prenom, date_naissance, sexe,
                       telephone, adresse, groupe_sanguin
                FROM patients WHERE id = ?
            """, (patient_id,)).fetchone()

            conn.close()

            try:
                birth_date = (
                    date.fromisoformat(patient[2])
                    if patient[2] else date(2000, 1, 1)
                )
            except (ValueError, TypeError):
                birth_date = date(2000, 1, 1)

            if birth_date < date(1900, 1, 1):
                birth_date = date(2000, 1, 1)

            sexe_options = ["Femme", "Homme"]

            blood_options = [
                "Non renseigné", "A+", "A-", "B+", "B-",
                "AB+", "AB-", "O+", "O-"
            ]

            current_sexe = (
                patient[3]
                if patient[3] in sexe_options else "Femme"
            )

            current_blood = (
                patient[6]
                if patient[6] in blood_options
                else "Non renseigné"
            )

            with st.form("form_modifier"):

                col1, col2 = st.columns(2)

                with col1:
                    nom_mod = st.text_input(
                        "Nom", value=patient[0] or ""
                    )

                    prenom_mod = st.text_input(
                        "Prénom", value=patient[1] or ""
                    )

                    date_mod = st.date_input(
                        "Date de naissance",
                        value=min(birth_date, date.today()),
                        min_value=date(1900, 1, 1),
                        max_value=date.today()
                    )

                    sexe_mod = st.selectbox(
                        "Sexe",
                        sexe_options,
                        index=sexe_options.index(current_sexe)
                    )

                with col2:
                    telephone_mod = st.text_input(
                        "Téléphone", value=patient[4] or ""
                    )

                    adresse_mod = st.text_input(
                        "Adresse", value=patient[5] or ""
                    )

                    blood_mod = st.selectbox(
                        "Groupe sanguin",
                        blood_options,
                        index=blood_options.index(current_blood)
                    )

                save = st.form_submit_button(
                    "Enregistrer les modifications"
                )

                if save:

                    nom_mod = clean_text(nom_mod)
                    prenom_mod = clean_text(prenom_mod)
                    telephone_mod = clean_text(telephone_mod)
                    adresse_mod = clean_text(adresse_mod)

                    errors_mod = validate_patient(
                        nom_mod, prenom_mod, date_mod, telephone_mod
                    )

                    if not errors_mod:
                        for d in find_duplicate_patients(
                            nom_mod, prenom_mod, date_mod,
                            exclude_id=patient_id
                        ):
                            errors_mod.append(
                                f"Un autre patient identique existe déjà "
                                f"(N° {d[0]}). Modification refusée pour "
                                f"éviter un doublon."
                            )

                    if not errors_mod:

                        conn = get_connection()

                        conn.execute("""
                            UPDATE patients
                            SET nom=?, prenom=?, date_naissance=?,
                                sexe=?, telephone=?, adresse=?,
                                groupe_sanguin=?
                            WHERE id=? AND actif=1
                        """, (
                            nom_mod.strip(),
                            prenom_mod.strip(),
                            str(date_mod),
                            sexe_mod,
                            telephone_mod.strip(),
                            adresse_mod.strip(),
                            blood_mod,
                            patient_id
                        ))

                        conn.commit()
                        conn.close()

                        changes = []
                        for label, old, new in [
                            ("nom", patient[0], nom_mod),
                            ("prénom", patient[1], prenom_mod),
                            ("date de naissance", patient[2], str(date_mod)),
                            ("sexe", patient[3], sexe_mod),
                            ("téléphone", patient[4], telephone_mod),
                            ("adresse", patient[5], adresse_mod),
                            ("groupe sanguin", patient[6], blood_mod)
                        ]:
                            if (old or "") != (new or ""):
                                changes.append(f"{label} : {old or '—'} → {new or '—'}")

                        log_action(
                            "MODIFICATION", "patients", patient_id,
                            "; ".join(changes) or "Aucun changement"
                        )
                        st.success("Patient modifié avec succès.")
                        st.rerun()

                    else:
                        for error in errors_mod:
                            st.error(error)

        else:
            st.info("Aucun patient actif.")

    elif operation == "Supprimer un patient":

        st.subheader("Supprimer / Archiver un patient")

        st.warning(
            "Le patient sera retiré de la liste active. "
            "Son dossier et ses consultations seront conservés."
        )

        conn = get_connection()

        patients = conn.execute("""
            SELECT id, nom, prenom
            FROM patients
            WHERE actif = 1
            ORDER BY nom, prenom
        """).fetchall()

        conn.close()

        if patients:

            choices = {
                f"{p[1]} {p[2]} (N° {p[0]})": p[0]
                for p in patients
            }

            selected = st.selectbox(
                "Choisir le patient à archiver",
                list(choices.keys()),
                key="archive_select"
            )

            patient_id = choices[selected]

            conn = get_connection()

            patient = conn.execute(
                "SELECT * FROM patients WHERE id=?",
                (patient_id,)
            ).fetchone()

            consultation_count = conn.execute("""
                SELECT COUNT(*) FROM consultations
                WHERE patient_id=?
            """, (patient_id,)).fetchone()[0]

            conn.close()

            st.write("**Nom :**", patient[1])
            st.write("**Prénom :**", patient[2])
            st.write("**Téléphone :**", patient[5])
            st.write("**Consultations conservées :**", consultation_count)

            confirm = st.checkbox(
                "Je confirme vouloir archiver ce patient.",
                key="confirm_archive"
            )

            if st.button(
                "Confirmer l'archivage",
                type="primary",
                disabled=not confirm
            ):

                conn = get_connection()

                conn.execute("""
                    UPDATE patients
                    SET actif = 0
                    WHERE id = ? AND actif = 1
                """, (patient_id,))

                conn.commit()
                conn.close()

                log_action(
                    "ARCHIVAGE", "patients", patient_id,
                    f"{patient[1]} {patient[2]}"
                )
                st.success(
                    "Patient archivé. Son historique médical est conservé."
                )
                st.rerun()

        else:
            st.info("Aucun patient actif.")

    elif operation == "Restaurer un patient":

        st.subheader("Restaurer un patient archivé")

        conn = get_connection()

        patients = conn.execute("""
            SELECT id, nom, prenom
            FROM patients
            WHERE actif = 0
            ORDER BY nom, prenom
        """).fetchall()

        conn.close()

        if patients:

            choices = {
                f"{p[1]} {p[2]} (N° {p[0]})": p[0]
                for p in patients
            }

            selected = st.selectbox(
                "Choisir le patient à restaurer",
                list(choices.keys())
            )

            patient_id = choices[selected]

            if st.button("Restaurer le patient"):

                conn = get_connection()

                conn.execute("""
                    UPDATE patients
                    SET actif = 1
                    WHERE id = ?
                """, (patient_id,))

                conn.commit()
                conn.close()

                log_action(
                    "RESTAURATION", "patients", patient_id,
                    "Patient remis en liste active"
                )
                st.success("Patient restauré avec succès.")
                st.rerun()

        else:
            st.info("Aucun patient archivé.")
# MEDICAL RECORDS
elif menu == "Dossiers médicaux":

    st.header("Dossiers médicaux")

    conn = get_connection()

    patients = conn.execute("""
        SELECT * FROM patients
        ORDER BY nom, prenom
    """).fetchall()

    conn.close()

    if patients:

        choices = {
            f"{p[1]} {p[2]} (N° {p[0]})": p[0]
            for p in patients
        }

        selected = st.selectbox(
            "Sélectionner le patient",
            list(choices.keys())
        )

        patient_id = choices[selected]

        conn = get_connection()

        patient = conn.execute("""
            SELECT * FROM patients WHERE id=?
        """, (patient_id,)).fetchone()

        consultations = conn.execute("""
            SELECT * FROM consultations
            WHERE patient_id=?
            ORDER BY consultation_date DESC, id DESC
        """, (patient_id,)).fetchall()

        conn.close()

        st.subheader("Informations du patient")

        col1, col2 = st.columns(2)

        with col1:
            st.write("**Nom :**", patient[1])
            st.write("**Prénom :**", patient[2])
            st.write("**Date de naissance :**", patient[3])
            st.write("**Sexe :**", patient[4])

        with col2:
            st.write("**Téléphone :**", patient[5])
            st.write("**Adresse :**", patient[6])
            st.write("**Groupe sanguin :**", patient[7])

        if patient[8] == 0:
            st.warning("Ce patient est archivé.")
        else:
            st.success("Patient actif")

        st.divider()

        st.subheader("Historique des consultations")

        if consultations:

            for consultation in consultations:

                with st.expander(
                    f"Consultation du {consultation[2]}"
                ):

                    st.write("**Motif :**", consultation[3])
                    st.write("**Symptômes :**", consultation[4])
                    st.write("**Diagnostic :**", consultation[5])
                    st.write("**Traitement :**", consultation[6])
                    st.write("**Notes :**", consultation[7])

        else:
            st.info("Aucune consultation enregistrée.")

    else:
        st.info("Aucun patient enregistré.")


# CONSULTATIONS
elif menu == "Consultations":

    st.header("Gestion des consultations")

    operation = st.radio(
        "Choisir une opération",
        [
            "Nouvelle consultation",
            "Modifier une consultation",
            "Supprimer une consultation"
        ],
        horizontal=True
    )

    conn = get_connection()

    patients = conn.execute("""
        SELECT id, nom, prenom, date_naissance
        FROM patients
        WHERE actif = 1
        ORDER BY nom, prenom
    """).fetchall()

    conn.close()

    if operation == "Nouvelle consultation":

        st.subheader("Nouvelle consultation")

        flash = st.session_state.pop("flash_success", None)
        if flash:
            st.success(flash)

        pending_c = st.session_state.get("pending_consultation")
        draft_c = st.session_state.get("consultation_draft", {})

        if not patients:
            st.info("Aucun patient actif. Veuillez ajouter un patient.")

        elif pending_c is None:

            patient_choices = {
                f"{p[1]} {p[2]} - né(e) le {p[3]} (N° {p[0]})": p[0]
                for p in patients
            }

            labels = list(patient_choices.keys())

            default_index = next(
                (
                    i for i, pid in enumerate(patient_choices.values())
                    if pid == draft_c.get("patient_id")
                ),
                0
            )

            selected_patient = st.selectbox(
                "Sélectionner le patient",
                labels,
                index=default_index
            )

            patient_id = patient_choices[selected_patient]

            st.caption(
                "Vérifiez l'identité : nom, prénom ET date de naissance "
                "(attention aux homonymes)."
            )

            with st.form("form_consultation"):

                consultation_date = st.date_input(
                    "Date de consultation",
                    value=draft_c.get("consultation_date", date.today()),
                    max_value=date.today()
                )

                motif = st.text_input(
                    "Motif de consultation *",
                    value=draft_c.get("motif", "")
                )
                symptomes = st.text_area(
                    "Symptômes", value=draft_c.get("symptomes", "")
                )
                diagnostic = st.text_area(
                    "Diagnostic", value=draft_c.get("diagnostic", "")
                )
                traitement = st.text_area(
                    "Traitement", value=draft_c.get("traitement", "")
                )
                notes = st.text_area(
                    "Notes complémentaires",
                    value=draft_c.get("notes", "")
                )

                submitted = st.form_submit_button(
                    "Vérifier avant d'enregistrer"
                )

                if submitted:

                    data = {
                        "patient_id": patient_id,
                        "patient_label": selected_patient,
                        "consultation_date": consultation_date,
                        "motif": clean_text(motif),
                        "symptomes": symptomes.strip(),
                        "diagnostic": diagnostic.strip(),
                        "traitement": traitement.strip(),
                        "notes": notes.strip()
                    }

                    st.session_state.consultation_draft = data

                    errors, warnings = check_consultation(
                        patient_id,
                        consultation_date,
                        data["motif"],
                        data["symptomes"],
                        data["diagnostic"],
                        data["traitement"]
                    )

                    if errors:
                        for error in errors:
                            st.error(error)
                    else:
                        data["warnings"] = warnings
                        st.session_state.pending_consultation = data
                        st.rerun()

        else:

            st.subheader("Vérification avant enregistrement")

            st.info(
                "Relisez la consultation et vérifiez qu'elle est "
                "rattachée au bon patient."
            )

            st.write("**Patient :**", pending_c["patient_label"])
            st.write(
                "**Date :**",
                pending_c["consultation_date"].strftime("%d/%m/%Y")
            )
            st.write("**Motif :**", pending_c["motif"])
            st.write("**Symptômes :**", pending_c["symptomes"] or "—")
            st.write("**Diagnostic :**", pending_c["diagnostic"] or "—")
            st.write("**Traitement :**", pending_c["traitement"] or "—")
            st.write("**Notes :**", pending_c["notes"] or "—")

            for warning in pending_c["warnings"]:
                st.warning(warning)

            confirmed = True

            if pending_c["warnings"]:
                confirmed = st.checkbox(
                    "J'ai vérifié ces points et je souhaite continuer.",
                    key="confirm_consultation_warnings"
                )

            col_a, col_b = st.columns(2)

            with col_a:
                if st.button(
                    "✅ Confirmer et enregistrer",
                    type="primary",
                    disabled=not confirmed
                ):

                    conn = get_connection()

                    cur_consult = conn.execute("""
                        INSERT INTO consultations
                        (patient_id, consultation_date, motif,
                         symptomes, diagnostic, traitement, notes)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (
                        pending_c["patient_id"],
                        str(pending_c["consultation_date"]),
                        pending_c["motif"],
                        pending_c["symptomes"],
                        pending_c["diagnostic"],
                        pending_c["traitement"],
                        pending_c["notes"]
                    ))

                    conn.commit()
                    conn.close()

                    log_action(
                        "CRÉATION", "consultations", cur_consult.lastrowid,
                        f"Patient N° {pending_c['patient_id']}, "
                        f"date {pending_c['consultation_date']}"
                    )
                    st.session_state.pop("pending_consultation", None)
                    st.session_state.pop("consultation_draft", None)
                    st.session_state.flash_success = (
                        "Consultation enregistrée avec succès."
                    )
                    st.rerun()

            with col_b:
                if st.button("✏️ Corriger la consultation"):
                    st.session_state.pop("pending_consultation", None)
                    st.rerun()

    elif operation == "Modifier une consultation":

        st.subheader("Modifier une consultation")

        conn = get_connection()

        consultations = conn.execute("""
            SELECT consultations.id,
                   consultations.consultation_date,
                   patients.nom,
                   patients.prenom,
                   consultations.patient_id
            FROM consultations
            JOIN patients
            ON consultations.patient_id = patients.id
            ORDER BY consultations.consultation_date DESC,
                     consultations.id DESC
        """).fetchall()

        conn.close()

        if consultations:

            consultation_choices = {
                f"{c[2]} {c[3]} - {c[1]} (N° {c[0]})": c[0]
                for c in consultations
            }

            selected_consultation = st.selectbox(
                "Sélectionner la consultation",
                list(consultation_choices.keys())
            )

            consultation_id = consultation_choices[
                selected_consultation
            ]

            conn = get_connection()

            consultation = conn.execute("""
                SELECT * FROM consultations
                WHERE id=?
            """, (consultation_id,)).fetchone()

            conn.close()

            try:
                consultation_date_value = (
                    date.fromisoformat(consultation[2])
                    if consultation[2]
                    else date.today()
                )
            except (ValueError, TypeError):
                consultation_date_value = date.today()

            with st.form("form_modifier_consultation"):

                date_mod = st.date_input(
                    "Date de consultation",
                    value=min(consultation_date_value, date.today()),
                    max_value=date.today()
                )

                motif_mod = st.text_input(
                    "Motif de consultation",
                    value=consultation[3] or ""
                )

                symptomes_mod = st.text_area(
                    "Symptômes",
                    value=consultation[4] or ""
                )

                diagnostic_mod = st.text_area(
                    "Diagnostic",
                    value=consultation[5] or ""
                )

                traitement_mod = st.text_area(
                    "Traitement",
                    value=consultation[6] or ""
                )

                notes_mod = st.text_area(
                    "Notes complémentaires",
                    value=consultation[7] or ""
                )

                save = st.form_submit_button(
                    "Enregistrer les modifications"
                )

                if save:

                    motif_mod = clean_text(motif_mod)

                    errors_c, _warnings_c = check_consultation(
                        consultation[1],
                        date_mod,
                        motif_mod,
                        symptomes_mod.strip(),
                        diagnostic_mod.strip(),
                        traitement_mod.strip(),
                        exclude_id=consultation_id
                    )

                    if errors_c:
                        for error in errors_c:
                            st.error(error)
                    else:

                        conn = get_connection()

                        conn.execute("""
                            UPDATE consultations
                            SET consultation_date=?,
                                motif=?,
                                symptomes=?,
                                diagnostic=?,
                                traitement=?,
                                notes=?
                            WHERE id=?
                        """, (
                            str(date_mod),
                            motif_mod,
                            symptomes_mod.strip(),
                            diagnostic_mod.strip(),
                            traitement_mod.strip(),
                            notes_mod.strip(),
                            consultation_id
                        ))

                        conn.commit()
                        conn.close()

                        changed_fields = [
                            label for label, old, new in [
                                ("date", consultation[2], str(date_mod)),
                                ("motif", consultation[3], motif_mod),
                                ("symptômes", consultation[4], symptomes_mod.strip()),
                                ("diagnostic", consultation[5], diagnostic_mod.strip()),
                                ("traitement", consultation[6], traitement_mod.strip()),
                                ("notes", consultation[7], notes_mod.strip())
                            ]
                            if (old or "") != (new or "")
                        ]

                        log_action(
                            "MODIFICATION", "consultations", consultation_id,
                            "Champs modifiés : "
                            + (", ".join(changed_fields) or "aucun")
                        )
                        st.success("Consultation modifiée avec succès.")
                        st.rerun()

        else:
            st.info("Aucune consultation enregistrée.")

    elif operation == "Supprimer une consultation":

        st.subheader("Supprimer une consultation")

        conn = get_connection()

        consultations = conn.execute("""
            SELECT consultations.id,
                   consultations.consultation_date,
                   patients.nom,
                   patients.prenom,
                   consultations.patient_id
            FROM consultations
            JOIN patients
            ON consultations.patient_id = patients.id
            ORDER BY consultations.consultation_date DESC,
                     consultations.id DESC
        """).fetchall()

        conn.close()

        if consultations:

            consultation_choices = {
                f"{c[2]} {c[3]} - {c[1]} (N° {c[0]})": c[0]
                for c in consultations
            }

            selected_consultation = st.selectbox(
                "Sélectionner la consultation à supprimer",
                list(consultation_choices.keys())
            )

            consultation_id = consultation_choices[
                selected_consultation
            ]

            conn = get_connection()

            consultation = conn.execute("""
                SELECT consultations.*,
                       patients.nom,
                       patients.prenom
                FROM consultations
                JOIN patients
                ON consultations.patient_id = patients.id
                WHERE consultations.id=?
            """, (consultation_id,)).fetchone()

            conn.close()

            st.write("**Patient :**", consultation[8], consultation[9])
            st.write("**Date :**", consultation[2])
            st.write("**Motif :**", consultation[3])
            st.write("**Symptômes :**", consultation[4])
            st.write("**Diagnostic :**", consultation[5])
            st.write("**Traitement :**", consultation[6])
            st.write("**Notes :**", consultation[7])

            st.warning(
                "Attention : cette action supprimera définitivement "
                "cette consultation."
            )

            confirm = st.checkbox(
                "Je confirme vouloir supprimer définitivement cette consultation."
            )

            if st.button(
                "Supprimer définitivement la consultation",
                type="primary",
                disabled=not confirm
            ):

                conn = get_connection()

                conn.execute("""
                    DELETE FROM consultations
                    WHERE id=? AND patient_id=?
                """, (
                    consultation_id,
                    consultation[1]
                ))

                conn.commit()
                conn.close()

                log_action(
                    "SUPPRESSION", "consultations", consultation_id,
                    f"Patient N° {consultation[1]} "
                    f"({consultation[8]} {consultation[9]}), "
                    f"date {consultation[2]}, "
                    f"motif : {consultation[3] or 'Sans motif'}"
                )
                st.success("Consultation supprimée avec succès.")
                st.rerun()

        else:
            st.info("Aucune consultation enregistrée.")
# RENDEZ-VOUS
elif menu == "Rendez-vous":

    st.header("Gestion des rendez-vous")

    operation = st.radio(
        "Choisir une opération",
        [
            "Nouveau rendez-vous",
            "Liste des rendez-vous",
            "Modifier un rendez-vous",
            "Annuler un rendez-vous"
        ],
        horizontal=True
    )

    if operation == "Nouveau rendez-vous":

        st.subheader("Nouveau rendez-vous")

        conn = get_connection()

        patients = conn.execute("""
            SELECT id, nom, prenom
            FROM patients
            WHERE actif=1
            ORDER BY nom, prenom
        """).fetchall()

        conn.close()

        if patients:

            patient_choices = {
                f"{p[1]} {p[2]} (N° {p[0]})": p[0]
                for p in patients
            }

            with st.form("form_nouveau_rendez_vous"):

                selected_patient = st.selectbox(
                    "Sélectionner le patient",
                    list(patient_choices.keys())
                )

                patient_id = patient_choices[selected_patient]

                date_rdv = st.date_input(
                    "Date du rendez-vous",
                    value=date.today()
                )

                heure = st.time_input("Heure du rendez-vous")

                motif = st.text_input("Motif du rendez-vous")
                notes = st.text_area("Notes")

                submitted = st.form_submit_button(
                    "Enregistrer le rendez-vous"
                )

                if submitted:

                    conn = get_connection()

                    cur_rdv = conn.execute("""
                        INSERT INTO rendez_vous
                        (patient_id, date_rendez_vous, heure,
                         motif, statut, notes)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (
                        patient_id,
                        str(date_rdv),
                        str(heure),
                        motif,
                        "En attente",
                        notes
                    ))

                    conn.commit()
                    conn.close()

                    log_action(
                        "CRÉATION", "rendez_vous", cur_rdv.lastrowid,
                        f"Patient N° {patient_id}, {date_rdv} à {heure}"
                    )
                    st.success("Rendez-vous enregistré avec succès.")
                    st.rerun()

        else:
            st.info("Aucun patient actif. Veuillez ajouter un patient.")

    elif operation == "Liste des rendez-vous":

        st.subheader("Liste des rendez-vous")

        conn = get_connection()

        rendez_vous = conn.execute("""
            SELECT rendez_vous.id,
                   patients.nom,
                   patients.prenom,
                   rendez_vous.date_rendez_vous,
                   rendez_vous.heure,
                   rendez_vous.motif,
                   rendez_vous.statut,
                   rendez_vous.notes
            FROM rendez_vous
            JOIN patients
            ON rendez_vous.patient_id = patients.id
            ORDER BY rendez_vous.date_rendez_vous DESC,
                     rendez_vous.heure DESC
        """).fetchall()

        conn.close()

        if rendez_vous:

            for rdv in rendez_vous:

                with st.expander(
                    f"{rdv[1]} {rdv[2]} - {rdv[3]} à {rdv[4]}"
                ):

                    st.write("**Motif :**", rdv[5])
                    st.write("**Statut :**", rdv[6])
                    st.write("**Notes :**", rdv[7])

        else:
            st.info("Aucun rendez-vous enregistré.")

    elif operation == "Modifier un rendez-vous":

        st.subheader("Modifier un rendez-vous")

        conn = get_connection()

        rendez_vous = conn.execute("""
            SELECT rendez_vous.id,
                   patients.nom,
                   patients.prenom,
                   rendez_vous.date_rendez_vous,
                   rendez_vous.heure
            FROM rendez_vous
            JOIN patients
            ON rendez_vous.patient_id = patients.id
            WHERE rendez_vous.statut != 'Annulé'
            ORDER BY rendez_vous.date_rendez_vous DESC,
                     rendez_vous.heure DESC
        """).fetchall()

        conn.close()

        if rendez_vous:

            rdv_choices = {
                f"{r[1]} {r[2]} - {r[3]} à {r[4]} (N° {r[0]})": r[0]
                for r in rendez_vous
            }

            selected_rdv = st.selectbox(
                "Sélectionner le rendez-vous à modifier",
                list(rdv_choices.keys())
            )

            rdv_id = rdv_choices[selected_rdv]

            conn = get_connection()

            rdv = conn.execute("""
                SELECT * FROM rendez_vous
                WHERE id=?
            """, (rdv_id,)).fetchone()

            patients = conn.execute("""
                SELECT id, nom, prenom
                FROM patients
                WHERE actif=1
                ORDER BY nom, prenom
            """).fetchall()

            conn.close()

            patient_choices = {
                f"{p[1]} {p[2]} (N° {p[0]})": p[0]
                for p in patients
            }

            if rdv[1] not in patient_choices.values():

                conn = get_connection()

                ancien_patient = conn.execute("""
                    SELECT id, nom, prenom
                    FROM patients
                    WHERE id=?
                """, (rdv[1],)).fetchone()

                conn.close()

                if ancien_patient:
                    patient_choices[
                        f"{ancien_patient[1]} {ancien_patient[2]} (N° {ancien_patient[0]}) - Archivé"
                    ] = ancien_patient[0]

            patient_labels = list(patient_choices.keys())

            selected_label = next(
                (
                    label for label, pid in patient_choices.items()
                    if pid == rdv[1]
                ),
                patient_labels[0]
            )

            try:
                date_value = date.fromisoformat(rdv[2])
            except (ValueError, TypeError):
                date_value = date.today()

            try:
                from datetime import time
                heure_value = time.fromisoformat(rdv[3])
            except (ValueError, TypeError):
                from datetime import time
                heure_value = time(9, 0)

            with st.form("form_modifier_rendez_vous"):

                selected_patient = st.selectbox(
                    "Patient",
                    patient_labels,
                    index=patient_labels.index(selected_label)
                )

                nouvelle_date = st.date_input(
                    "Date du rendez-vous",
                    value=date_value
                )

                nouvelle_heure = st.time_input(
                    "Heure du rendez-vous",
                    value=heure_value
                )

                nouveau_motif = st.text_input(
                    "Motif du rendez-vous",
                    value=rdv[4] or ""
                )

                nouvelles_notes = st.text_area(
                    "Notes",
                    value=rdv[6] or ""
                )

                save_rdv = st.form_submit_button(
                    "Enregistrer les modifications"
                )

                if save_rdv:

                    conn = get_connection()

                    conn.execute("""
                        UPDATE rendez_vous
                        SET patient_id=?,
                            date_rendez_vous=?,
                            heure=?,
                            motif=?,
                            notes=?
                        WHERE id=?
                    """, (
                        patient_choices[selected_patient],
                        str(nouvelle_date),
                        str(nouvelle_heure),
                        nouveau_motif,
                        nouvelles_notes,
                        rdv_id
                    ))

                    conn.commit()
                    conn.close()

                    log_action(
                        "MODIFICATION", "rendez_vous", rdv_id,
                        f"Patient N° {patient_choices[selected_patient]}, "
                        f"{nouvelle_date} à {nouvelle_heure}"
                    )
                    st.success("Rendez-vous modifié avec succès.")
                    st.rerun()

        else:
            st.info("Aucun rendez-vous à modifier.")

    elif operation == "Annuler un rendez-vous":

        st.subheader("Annuler un rendez-vous")

        conn = get_connection()

        rendez_vous = conn.execute("""
            SELECT rendez_vous.id,
                   patients.nom,
                   patients.prenom,
                   rendez_vous.date_rendez_vous,
                   rendez_vous.heure,
                   rendez_vous.motif
            FROM rendez_vous
            JOIN patients
            ON rendez_vous.patient_id = patients.id
            WHERE rendez_vous.statut = 'En attente'
            ORDER BY rendez_vous.date_rendez_vous DESC,
                     rendez_vous.heure DESC
        """).fetchall()

        conn.close()

        if rendez_vous:

            rdv_choices = {
                f"{r[1]} {r[2]} - {r[3]} à {r[4]} (N° {r[0]})": r[0]
                for r in rendez_vous
            }

            selected_rdv = st.selectbox(
                "Sélectionner le rendez-vous à annuler",
                list(rdv_choices.keys())
            )

            rdv_id = rdv_choices[selected_rdv]

            rdv = next(
                r for r in rendez_vous if r[0] == rdv_id
            )

            st.write("**Patient :**", rdv[1], rdv[2])
            st.write("**Date :**", rdv[3])
            st.write("**Heure :**", rdv[4])
            st.write("**Motif :**", rdv[5])

            confirm_cancel = st.checkbox(
                "Je confirme vouloir annuler ce rendez-vous."
            )

            if st.button(
                "Confirmer l'annulation",
                type="primary",
                disabled=not confirm_cancel
            ):

                conn = get_connection()

                conn.execute("""
                    UPDATE rendez_vous
                    SET statut='Annulé'
                    WHERE id=?
                """, (rdv_id,))

                conn.commit()
                conn.close()

                log_action(
                    "ANNULATION", "rendez_vous", rdv_id,
                    f"Patient {rdv[1]} {rdv[2]}, {rdv[3]} à {rdv[4]}"
                )
                st.success("Rendez-vous annulé avec succès.")
                st.rerun()

        else:
            st.info("Aucun rendez-vous en attente.")


# RECHERCHE
elif menu == "Recherche":

    st.header("Recherche")

    search = st.text_input(
        "Rechercher un patient par nom, prénom ou téléphone"
    )

    if search:

        conn = get_connection()

        results = conn.execute("""
            SELECT id, nom, prenom, telephone, adresse
            FROM patients
            WHERE nom LIKE ?
               OR prenom LIKE ?
               OR telephone LIKE ?
            ORDER BY nom, prenom
        """, (
            f"%{search}%",
            f"%{search}%",
            f"%{search}%"
        )).fetchall()

        conn.close()

        if results:

            for patient in results:

                st.write("---")
                st.write("**Nom :**", patient[1])
                st.write("**Prénom :**", patient[2])
                st.write("**Téléphone :**", patient[3])
                st.write("**Adresse :**", patient[4])
                st.write("**Numéro du dossier :**", patient[0])

        else:
            st.warning("Aucun résultat trouvé.")


# QUALITÉ DES DONNÉES
elif menu == "Qualité des données":

    st.header("🛡️ Qualité des données et erreurs de saisie")

    st.caption(
        "Erreurs de saisie dans le système informatique sanitaire : "
        "identification des risques et bonnes pratiques de "
        "l'assistant médical de santé publique."
    )

    tab_types, tab_risques, tab_pratiques, tab_controles, tab_audit = st.tabs([
        "📚 Types d'erreurs",
        "⚠️ Risques",
        "✅ Bonnes pratiques",
        "🛡️ Contrôles MEDI-DATA",
        "🔍 Audit des données"
    ])

    with tab_types:

        st.subheader("Identifier les erreurs de saisie")

        st.markdown("""
| Type d'erreur | Exemple | Conséquence possible |
|---|---|---|
| **Faute de frappe / orthographe** | « Derouiche » saisi « Derouich » | Patient introuvable à la recherche, dossier en double |
| **Inversion nom / prénom** | Nom « Karim », prénom « Benali » | Mauvaise identification, courrier mal adressé |
| **Erreur de date** | Jour et mois inversés (03/04 au lieu de 04/03) | Âge faux, calcul de dose erroné, suivi vaccinal faux |
| **Valeur par défaut non modifiée** | Date de naissance laissée à 01/01/2000 | Données fausses qui semblent valides |
| **Mauvais patient** | Homonymes, clic sur la mauvaise ligne | Diagnostic ou traitement dans le dossier d'un autre |
| **Doublon** | Même patient enregistré deux fois | Historique médical fragmenté |
| **Omission** | Allergie, diagnostic ou téléphone non saisi | Information critique manquante |
| **Erreur de codage** | Mauvais groupe sanguin ou mauvais sexe | Risque transfusionnel, statistiques faussées |
| **Erreur numérique** | Chiffre du téléphone, dose, poids | Patient injoignable, surdosage ou sous-dosage |
| **Copier-coller** | Texte d'une ancienne consultation recopié | Information périmée ou fausse |
| **Saisie différée** | Dossier rempli de mémoire en fin de journée | Oublis et approximations |
        """)

    with tab_risques:

        st.subheader("Risques liés aux erreurs de saisie")

        col1, col2 = st.columns(2)

        with col1:
            st.markdown("""
**🧑‍⚕️ Pour le patient (sécurité)**
- Traitement ou diagnostic attribué au mauvais patient
- Groupe sanguin erroné (risque transfusionnel grave)
- Allergie ou antécédent non enregistré
- Rendez-vous manqué : téléphone erroné
- Retard de prise en charge : dossier introuvable

**🏥 Pour l'établissement (organisation)**
- Perte de temps : recherche, correction, ressaisie
- Doublons et dossiers fragmentés
- Perte de confiance des équipes dans le système
            """)

        with col2:
            st.markdown("""
**📊 Pour la santé publique**
- Statistiques fausses (incidence, couverture vaccinale)
- Alertes épidémiologiques retardées ou manquées
- Mauvaises décisions de planification et de ressources

**⚖️ Pour l'éthique et le droit**
- Responsabilité professionnelle engagée
- Atteinte à la confidentialité (information dans le mauvais dossier)
- Non-respect des règles de protection des données personnelles
            """)

        st.info(
            "Principe clé : une erreur de saisie n'est pas seulement "
            "une faute administrative, elle peut devenir une erreur "
            "médicale."
        )

    with tab_pratiques:

        st.subheader("Bonnes pratiques de l'assistant médical")

        col1, col2, col3 = st.columns(3)

        with col1:
            st.markdown("""
**Avant la saisie**
- Vérifier l'identité avec **deux identifiants** (nom + date de naissance)
- Demander un document officiel si possible
- Faire épeler les noms difficiles
- Utiliser des formats uniformes (JJ/MM/AAAA)
            """)

        with col2:
            st.markdown("""
**Pendant la saisie**
- Ne jamais saisir de mémoire : saisir au moment de l'acte
- Ne pas laisser les valeurs par défaut
- Ne pas copier-coller sans relire
- Remplir tous les champs essentiels
- Chercher un patient existant avant d'en créer un
            """)

        with col3:
            st.markdown("""
**Après la saisie**
- **Relire** l'écran de vérification avant de valider
- Corriger toute erreur trouvée sans attendre
- Se déconnecter en quittant le poste
- Renseigner son nom d'opérateur : chaque action est tracée dans le **journal d'audit**
- Signaler les erreurs : culture de sécurité sans blâme
            """)

        st.divider()

        st.markdown("""
**Checklist avant de valider**

1. ☐ Le patient est le bon (nom, prénom, date de naissance)
2. ☐ La date et l'heure sont correctes
3. ☐ Aucun champ essentiel n'est vide
4. ☐ Le téléphone a été relu chiffre par chiffre
5. ☐ Aucun doublon n'existe déjà
6. ☐ Le texte est le mien, pas un ancien texte recopié

**Organisation**
- Former régulièrement le personnel à la saisie
- Faire des sauvegardes régulières de la base
- Réaliser un audit périodique de la qualité des données
- Protéger la confidentialité : accès personnel, jamais de partage de session
        """)

    with tab_controles:

        st.subheader("Contrôles intégrés dans MEDI-DATA")

        st.markdown("""
| Risque | Contrôle dans l'application |
|---|---|
| Nom/prénom vides ou avec chiffres et symboles | Validation du format des noms |
| Espaces en trop | Nettoyage automatique des champs |
| Date de naissance future ou avant 1900 | Date limitée à aujourd'hui + validation |
| Valeur par défaut oubliée (01/01/2000) | Avertissement à l'étape de vérification |
| Téléphone invalide | Validation : 8 à 15 chiffres, caractères autorisés |
| Doublon de patient | Détection nom + prénom + date de naissance |
| Mauvais patient (homonymes) | Date de naissance affichée dans la liste de sélection |
| Consultation sans motif | Motif obligatoire |
| Consultation datée dans le futur ou avant la naissance | Blocage de l'enregistrement |
| Consultation en double le même jour | Avertissement à confirmer |
| Diagnostic, symptômes ou traitement vides | Avertissement à confirmer |
| Validation hâtive | Écran « Vérification avant enregistrement » |
| Suppression accidentelle | Confirmation obligatoire, archivage des patients |
| Modification non traçable | Journal d'audit : qui, quand, quoi |
| Statistiques faussées sans le savoir | Page « Santé publique » : taux de fiabilité et simulateur d'erreur |
        """)

    with tab_audit:

        st.subheader("Audit de la qualité des données")
        st.caption(
            "Analyse en direct de la base : anomalies à corriger "
            "(les données ne sont pas modifiées)."
        )

        conn = get_connection()

        audit_patients = conn.execute("""
            SELECT id, nom, prenom, date_naissance,
                   telephone, groupe_sanguin
            FROM patients
            WHERE actif = 1
        """).fetchall()

        audit_consultations = conn.execute("""
            SELECT consultations.id, patients.nom, patients.prenom,
                   consultations.consultation_date,
                   consultations.motif, consultations.diagnostic,
                   patients.date_naissance
            FROM consultations
            JOIN patients ON consultations.patient_id = patients.id
        """).fetchall()

        audit_rdv = conn.execute("""
            SELECT rendez_vous.id, patients.nom, patients.prenom,
                   rendez_vous.date_rendez_vous, rendez_vous.statut
            FROM rendez_vous
            JOIN patients ON rendez_vous.patient_id = patients.id
        """).fetchall()

        conn.close()

        today = date.today()
        issues = {}

        def add_issue(category, **row):
            issues.setdefault(category, []).append(row)

        seen = {}

        for p in audit_patients:

            person = {"N°": p[0], "Nom": p[1], "Prénom": p[2]}
            birth = parse_date(p[3])

            if not birth:
                add_issue("Date de naissance absente ou illisible", **person)
            elif birth > today or birth < date(1900, 1, 1):
                add_issue(
                    "Date de naissance invraisemblable",
                    **person, **{"Date": p[3]}
                )
            elif birth == DEFAULT_BIRTH_DATE:
                add_issue(
                    "Date de naissance = valeur par défaut (01/01/2000)",
                    **person
                )

            if not (p[4] or "").strip():
                add_issue("Téléphone manquant", **person)
            elif not valid_phone(p[4].strip()):
                add_issue(
                    "Téléphone au format invalide",
                    **person, **{"Téléphone": p[4]}
                )

            if not valid_name(clean_text(p[1])) or not valid_name(clean_text(p[2])):
                add_issue(
                    "Nom ou prénom avec caractères suspects",
                    **person
                )

            if p[5] in (None, "", "Non renseigné"):
                add_issue("Groupe sanguin non renseigné", **person)

            key = (clean_text(p[1]).casefold(), clean_text(p[2]).casefold(), p[3])
            seen.setdefault(key, []).append(p[0])

        for key, ids in seen.items():
            if len(ids) > 1:
                add_issue(
                    "Doublons possibles de patients",
                    **{
                        "Nom": key[0], "Prénom": key[1],
                        "Date de naissance": key[2],
                        "N° des dossiers": ", ".join(str(i) for i in ids)
                    }
                )

        for c in audit_consultations:

            ref = {
                "N°": c[0], "Patient": f"{c[1]} {c[2]}",
                "Date": c[3]
            }
            c_date = parse_date(c[3])
            birth = parse_date(c[6])

            if not (c[4] or "").strip():
                add_issue("Consultation sans motif", **ref)

            if not (c[5] or "").strip():
                add_issue("Consultation sans diagnostic", **ref)

            if not c_date:
                add_issue("Date de consultation illisible", **ref)
            elif c_date > today:
                add_issue("Consultation datée dans le futur", **ref)
            elif birth and c_date < birth:
                add_issue("Consultation antérieure à la naissance", **ref)

        for r in audit_rdv:

            r_date = parse_date(r[3])

            if r[4] == "En attente" and r_date and r_date < today:
                add_issue(
                    "Rendez-vous passé toujours « En attente »",
                    **{
                        "N°": r[0], "Patient": f"{r[1]} {r[2]}",
                        "Date": r[3]
                    }
                )

        total_records = (
            len(audit_patients) + len(audit_consultations) + len(audit_rdv)
        )
        total_issues = sum(len(v) for v in issues.values())

        col1, col2, col3 = st.columns(3)
        col1.metric("Enregistrements analysés", total_records)
        col2.metric("Anomalies détectées", total_issues)
        col3.metric("Types d'anomalies", len(issues))

        if not issues:
            st.success("Aucune anomalie détectée. Bon travail !")
        else:
            for category, rows in issues.items():
                with st.expander(f"{category} ({len(rows)})"):
                    st.dataframe(rows, use_container_width=True)


# SANTÉ PUBLIQUE
elif menu == "Santé publique":

    import pandas as pd
    from collections import Counter

    st.header("📈 Indicateurs de santé publique")

    st.caption(
        "Les indicateurs de santé publique sont calculés à partir des "
        "données saisies : une erreur de saisie fausse directement les "
        "statistiques, donc les décisions qui en découlent."
    )

    conn = get_connection()

    sp_patients = conn.execute("""
        SELECT id, nom, prenom, date_naissance, sexe,
               telephone, groupe_sanguin
        FROM patients
        WHERE actif = 1
    """).fetchall()

    sp_consultations = conn.execute("""
        SELECT consultation_date, motif, diagnostic
        FROM consultations
    """).fetchall()

    conn.close()

    today = date.today()

    # Âges exploitables : date valide, non future, différente de la
    # valeur par défaut du formulaire (01/01/2000, suspecte)
    valid_ages = {}

    for p in sp_patients:
        birth = parse_date(p[3])
        if birth and birth != DEFAULT_BIRTH_DATE and birth <= today:
            age = compute_age(birth, today)
            if 0 <= age <= 120:
                valid_ages[p[0]] = (birth, age)

    n_patients = len(sp_patients)
    n_cons = len(sp_consultations)

    checks = [
        ("Date de naissance valide", len(valid_ages), n_patients),
        (
            "Téléphone valide",
            sum(
                1 for p in sp_patients
                if (p[5] or "").strip() and valid_phone(p[5].strip())
            ),
            n_patients
        ),
        (
            "Groupe sanguin renseigné",
            sum(
                1 for p in sp_patients
                if p[6] not in (None, "", "Non renseigné")
            ),
            n_patients
        ),
        (
            "Consultations avec motif",
            sum(1 for c in sp_consultations if (c[1] or "").strip()),
            n_cons
        ),
        (
            "Consultations avec diagnostic",
            sum(1 for c in sp_consultations if (c[2] or "").strip()),
            n_cons
        )
    ]

    rates = [ok / total * 100 for _, ok, total in checks if total]
    reliability = sum(rates) / len(rates) if rates else 0

    ages_list = [a for _, a in valid_ages.values()]
    mean_age = sum(ages_list) / len(ages_list) if ages_list else None

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Patients actifs", n_patients)
    col2.metric("Consultations", n_cons)
    col3.metric(
        "Âge moyen",
        f"{mean_age:.1f} ans" if mean_age is not None else "—"
    )
    col4.metric("Fiabilité des données", f"{reliability:.0f} %")

    if not sp_patients:

        st.info("Aucun patient actif : aucune statistique à afficher.")

    else:

        tab_ind, tab_fiab, tab_sim = st.tabs([
            "📊 Indicateurs",
            "🔎 Fiabilité des données",
            "🧪 Simulateur d'erreur"
        ])

        with tab_ind:

            col1, col2 = st.columns(2)

            with col1:

                st.subheader("Tranches d'âge")

                if valid_ages:
                    age_counts = {g[2]: 0 for g in AGE_GROUPS}
                    for _, age in valid_ages.values():
                        age_counts[age_group(age)] += 1

                    st.bar_chart(pd.DataFrame({"Patients": age_counts}))
                else:
                    st.info("Aucune date de naissance exploitable.")

                excluded = n_patients - len(valid_ages)

                if excluded:
                    st.warning(
                        f"{excluded} patient(s) exclu(s) de ce calcul : "
                        f"date de naissance absente, invalide ou égale à "
                        f"la valeur par défaut (01/01/2000)."
                    )

            with col2:

                st.subheader("Répartition par sexe")

                sexe_counts = Counter(
                    p[4] or "Non renseigné" for p in sp_patients
                )
                st.bar_chart(pd.DataFrame({"Patients": dict(sexe_counts)}))

            col3, col4 = st.columns(2)

            with col3:

                st.subheader("Groupes sanguins")

                blood_counts = Counter(
                    p[6] or "Non renseigné" for p in sp_patients
                )
                st.bar_chart(pd.DataFrame({"Patients": dict(blood_counts)}))

            with col4:

                st.subheader("Consultations par mois")

                month_counts = Counter(
                    c[0][:7] for c in sp_consultations
                    if parse_date(c[0])
                )

                if month_counts:
                    st.bar_chart(
                        pd.DataFrame(
                            {"Consultations": dict(sorted(month_counts.items()))}
                        )
                    )
                else:
                    st.info("Aucune consultation datée.")

            st.subheader("Motifs de consultation les plus fréquents")

            motif_counter = Counter()
            motif_label = {}

            for c in sp_consultations:
                motif = clean_text(c[1])
                if motif:
                    key = motif.casefold()
                    motif_counter[key] += 1
                    motif_label.setdefault(key, motif)

            if motif_counter:
                st.dataframe(
                    [
                        {"Motif": motif_label[k], "Consultations": n}
                        for k, n in motif_counter.most_common(5)
                    ],
                    use_container_width=True
                )
                st.caption(
                    "Attention : « Fièvre », « fievre » et « Fiévre » "
                    "seraient comptés comme trois motifs différents. "
                    "Une saisie non standardisée fragmente les statistiques."
                )
            else:
                st.info("Aucun motif enregistré.")

        with tab_fiab:

            st.subheader("Taux de complétude et de validité")

            for label, ok, total in checks:
                pct = ok / total * 100 if total else 0
                st.progress(
                    pct / 100,
                    text=f"{label} : {ok}/{total} ({pct:.0f} %)"
                )

            st.divider()

            if reliability >= 100:
                st.success(
                    "Toutes les données contrôlées sont complètes et "
                    "valides : les indicateurs sont fiables."
                )
            elif reliability >= 80:
                st.warning(
                    "Fiabilité acceptable, mais certaines données sont "
                    "manquantes ou invalides. Consultez l'onglet "
                    "« Audit des données » de la page Qualité des données."
                )
            else:
                st.error(
                    "Fiabilité insuffisante : les indicateurs ne doivent "
                    "pas servir à une décision de santé publique avant "
                    "correction des données."
                )

            st.info(
                "Principe : un indicateur n'est fiable que si les données "
                "qui le fondent sont complètes et exactes. "
                "Qualité de la saisie = qualité de la décision."
            )

        with tab_sim:

            st.subheader("Simulateur : effet d'une erreur de saisie")

            st.write(
                "Choisissez un patient et simulez une erreur de saisie "
                "courante pour voir son effet sur l'âge et sur les "
                "statistiques par tranche d'âge."
            )

            sim_choices = {
                f"{p[1]} {p[2]} (N° {p[0]})": p[0]
                for p in sp_patients if p[0] in valid_ages
            }

            if not sim_choices:
                st.info("Aucun patient avec une date de naissance exploitable.")
            else:

                sim_label = st.selectbox(
                    "Patient", list(sim_choices.keys()), key="sim_patient"
                )

                birth, real_age = valid_ages[sim_choices[sim_label]]

                mode = st.radio(
                    "Type d'erreur simulée",
                    [
                        "Inversion jour / mois",
                        "Erreur sur l'année de naissance"
                    ],
                    horizontal=True
                )

                new_birth = None

                if mode == "Inversion jour / mois":

                    if birth.day <= 12 and birth.day != birth.month:
                        new_birth = date(birth.year, birth.day, birth.month)
                    else:
                        st.info(
                            "Pour ce patient, l'inversion jour/mois donne "
                            "la même date ou une date impossible. "
                            "Essayez un autre patient ou l'autre erreur."
                        )

                else:

                    shift = st.slider(
                        "Erreur sur l'année (en années)", -20, 20, 10
                    )

                    try:
                        new_birth = date(
                            birth.year + shift, birth.month, birth.day
                        )
                    except ValueError:
                        new_birth = date(birth.year + shift, birth.month, 28)

                if new_birth is not None:

                    if new_birth > today:

                        st.success(
                            "Cette erreur donnerait une date de naissance "
                            "dans le futur : elle serait BLOQUÉE par le "
                            "contrôle de saisie de MEDI-DATA."
                        )

                    else:

                        wrong_age = compute_age(new_birth, today)

                        col1, col2 = st.columns(2)

                        with col1:
                            st.markdown("**✅ Saisie correcte**")
                            st.write("Date :", birth.strftime("%d/%m/%Y"))
                            st.write("Âge :", f"{real_age} ans")
                            st.write("Tranche :", age_group(real_age))

                        with col2:
                            st.markdown("**❌ Saisie erronée**")
                            st.write("Date :", new_birth.strftime("%d/%m/%Y"))
                            st.write("Âge :", f"{wrong_age} ans")
                            st.write("Tranche :", age_group(wrong_age))

                        if age_group(wrong_age) != age_group(real_age):
                            st.error(
                                f"Le patient change de tranche d'âge "
                                f"({age_group(real_age)} → "
                                f"{age_group(wrong_age)}) : les statistiques "
                                f"par âge sont faussées."
                            )
                        elif wrong_age != real_age:
                            st.warning(
                                f"L'âge est faux de {abs(wrong_age - real_age)} "
                                f"an(s) : risque d'erreur de dosage ou de suivi."
                            )
                        else:
                            st.info("Cette erreur ne change pas l'âge calculé.")

                st.divider()

                st.write(
                    f"**Effet d'un doublon :** si un même patient est "
                    f"enregistré deux fois, le nombre de patients passe de "
                    f"{n_patients} à {n_patients + 1} "
                    f"(+{1 / n_patients * 100:.0f} %), et son historique "
                    f"médical est réparti sur deux dossiers."
                )


# JOURNAL D'AUDIT
elif menu == "Journal d'audit":

    import csv
    import io

    st.header("🧾 Journal d'audit (traçabilité)")

    st.caption(
        "Chaque création, modification, suppression ou archivage est "
        "enregistré avec la date, l'heure et le nom de l'opérateur. "
        "Cela permet de retrouver l'origine d'une erreur et de la "
        "corriger. Le journal ne contient pas le contenu médical détaillé."
    )

    conn = get_connection()

    journal = conn.execute("""
        SELECT id, date_heure, operateur, action, table_cible,
               enregistrement_id, details
        FROM journal_audit
        ORDER BY id DESC
        LIMIT 1000
    """).fetchall()

    conn.close()

    if not journal:

        st.info(
            "Le journal est vide. Il se remplira dès la prochaine "
            "action (ajout, modification, archivage...)."
        )

    else:

        all_actions = sorted({row[3] for row in journal})

        selected_actions = st.multiselect(
            "Filtrer par action",
            all_actions,
            default=all_actions
        )

        rows = [
            {
                "N°": r[0],
                "Date et heure": r[1],
                "Opérateur": r[2],
                "Action": r[3],
                "Table": r[4],
                "N° enregistrement": r[5],
                "Détails": r[6]
            }
            for r in journal if r[3] in selected_actions
        ]

        st.metric("Actions affichées", len(rows))

        st.dataframe(rows, use_container_width=True)

        buffer = io.StringIO()
        writer = csv.writer(buffer, delimiter=";")
        writer.writerow(
            ["N°", "Date et heure", "Opérateur", "Action",
             "Table", "N° enregistrement", "Détails"]
        )
        for row in rows:
            writer.writerow(list(row.values()))

        st.download_button(
            "⬇️ Télécharger le journal (CSV)",
            data=buffer.getvalue().encode("utf-8-sig"),
            file_name="journal_audit.csv",
            mime="text/csv"
        )


# SETTINGS
elif menu == "Paramètres":

    st.header("Paramètres")

    st.subheader("MEDI-DATA")

    st.write("Application de gestion des dossiers médicaux")

    st.write("Version : 1.7")

    st.divider()

    st.subheader("Fonctionnalités disponibles")

    st.write("✔ Gestion des patients")
    st.write("✔ Dossiers médicaux")
    st.write("✔ Gestion des consultations")
    st.write("✔ Modification et suppression des consultations")
    st.write("✔ Gestion des rendez-vous")
    st.write("✔ Modification des rendez-vous")
    st.write("✔ Annulation des rendez-vous")
    st.write("✔ Recherche des patients")
    st.write("✔ Contrôles de saisie et vérification avant enregistrement")
    st.write("✔ Qualité des données et audit")
    st.write("✔ Indicateurs de santé publique et simulateur d'erreur")
    st.write("✔ Journal d'audit (traçabilité des actions)")

    st.divider()

    st.subheader("Cadre du projet")

    st.write(
        "Prototype réalisé pour illustrer le thème : "
        "**Erreurs de saisie dans le système informatique sanitaire : "
        "identification des risques et bonnes pratiques de l'assistant "
        "médical de santé publique.**"
    )

    st.divider()

    st.subheader("Limites actuelles et perspectives d'amélioration")

    st.markdown("""
**Limites du prototype**
- Pas d'authentification : le nom d'opérateur est déclaratif
- Pas de gestion des rôles et des permissions
- Base SQLite non chiffrée, mono-poste
- Pas de sauvegarde automatique de la base
- Pas de codification standard (CIM-10) des diagnostics

**Perspectives**
- Connexion sécurisée par compte et gestion des rôles
- Chiffrement des données et sauvegardes automatiques
- Listes normalisées (motifs, diagnostics) pour éviter les variantes d'écriture
- Interopérabilité avec les systèmes d'information de santé
- Tableaux de bord épidémiologiques avancés
    """)

    st.info("MEDI-DATA - Application de gestion médicale.")