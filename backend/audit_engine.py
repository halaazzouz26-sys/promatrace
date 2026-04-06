# backend/audit_engine.py
# Module B — Audit de conformité multi-normes
# ISO 13485 / ISO 11135 / ISO 11737 / ISO 15223 / ISO 14971
# Développé par Hala Azzouz — PFE Ingénierie Biomédicale

from datetime import datetime, timedelta
import json

def get_all_data_lot(lot_num, conn):
    """Récupère toutes les données d'un lot depuis MySQL"""
    cursor = conn.cursor(dictionary=True)

    # OF associé au lot
    cursor.execute(
        "SELECT * FROM ordres_fabrication WHERE lot=%s", (lot_num,))
    of = cursor.fetchone()
    of_num = of['num'] if of else None

    # Contrôles MP
    mp = []
    if of_num:
        cursor.execute(
            "SELECT * FROM controles_mp WHERE of_num=%s", (of_num,))
        mp = cursor.fetchall()

    # Contrôles production
    prod = []
    if of_num:
        cursor.execute(
            "SELECT * FROM controles_production WHERE of_num=%s", (of_num,))
        prod = cursor.fetchall()

    # Étiquettes / conditionnement
    etiq = []
    if of_num:
        cursor.execute(
            "SELECT * FROM controles_etiquettes WHERE of_num=%s", (of_num,))
        etiq = cursor.fetchall()

    # Produit fini
    cursor.execute(
        "SELECT * FROM produits_finis WHERE lot_pf=%s", (lot_num,))
    pf = cursor.fetchone()

    # Stérilisation
    cursor.execute(
        "SELECT * FROM sterilisation WHERE lot_pf=%s", (lot_num,))
    steril = cursor.fetchone()

    # Bulletins labo
    cursor.execute(
        "SELECT * FROM bulletins_labo WHERE numero_lot=%s", (lot_num,))
    labo = cursor.fetchone()

    # Non-conformités
    cursor.execute(
        "SELECT * FROM non_conformites WHERE of_lot LIKE %s",
        (f"%{lot_num}%",))
    nc = cursor.fetchall()

    cursor.close()

    return {
        'lot': lot_num,
        'of': of,
        'mp': mp,
        'prod': prod,
        'etiq': etiq,
        'pf': pf,
        'steril': steril,
        'labo': labo,
        'nc': nc
    }


def verifier_article(conforme, article, exigence, ecart=None, action=None):
    """Structure standard d'un résultat de vérification"""
    return {
        'article': article,
        'exigence': exigence,
        'conforme': conforme,
        'statut': 'CONFORME' if conforme else 'NON CONFORME',
        'ecart': ecart,
        'action': action
    }


# ══════════════════════════════════════════════════
# ISO 13485 — Système de Management Qualité DM
# ══════════════════════════════════════════════════

def audit_iso13485(data):
    resultats = []

    # §4.2.4 — Enregistrements qualité
    nb_enreg = (len(data['mp']) + len(data['prod']) +
                len(data['nc']) + (1 if data['labo'] else 0))
    resultats.append(verifier_article(
        conforme=nb_enreg > 0,
        article='ISO 13485 §4.2.4',
        exigence='Les enregistrements qualité doivent être maintenus',
        ecart=None if nb_enreg > 0 else 'Aucun enregistrement trouvé',
        action=None if nb_enreg > 0 else 'Enregistrer tous les contrôles'
    ))

    # §7.4.1 — Fournisseur évalué
    resultats.append(verifier_article(
        conforme=len(data['mp']) > 0,
        article='ISO 13485 §7.4.1',
        exigence='Les fournisseurs doivent être évalués et sélectionnés',
        ecart=None if data['mp'] else 'Aucune fiche fournisseur MP',
        action=None if data['mp'] else 'Compléter fiche FR42-PSR03'
    ))

    # §7.4.3 — Vérification MP à réception
    mp_nc = [x for x in data['mp']
             if x.get('decision','').startswith('Non')]
    resultats.append(verifier_article(
        conforme=len(data['mp']) > 0 and len(mp_nc) == 0,
        article='ISO 13485 §7.4.3',
        exigence='Le produit acheté doit être vérifié à réception',
        ecart=f"{len(mp_nc)} MP non conforme(s)" if mp_nc else None,
        action='Traiter les MP NC avant utilisation' if mp_nc else None
    ))

    # §7.5.1 — Maîtrise de la production
    resultats.append(verifier_article(
        conforme=len(data['prod']) > 0,
        article='ISO 13485 §7.5.1',
        exigence='La production doit être réalisée dans des conditions maîtrisées',
        ecart=None if data['prod'] else 'Aucun contrôle production enregistré',
        action=None if data['prod'] else 'Effectuer contrôles FR40-PSR03 (30 min)'
    ))

    # §7.5.3 — Identification et traçabilité
    tracabilite_complete = all([
        data['of'], data['mp'], data['prod'], data['pf']
    ])
    resultats.append(verifier_article(
        conforme=tracabilite_complete,
        article='ISO 13485 §7.5.3',
        exigence='Le produit doit être identifié et tracé tout au long de la réalisation',
        ecart=None if tracabilite_complete else 'Chaîne de traçabilité incomplète',
        action=None if tracabilite_complete else 'Compléter les données manquantes'
    ))

    # §7.5.5 — Conservation du produit
    vide_ligne_ok = any(
        e.get('vide_ligne') == 'Oui' for e in data['etiq']
    ) if data['etiq'] else False
    resultats.append(verifier_article(
        conforme=len(data['etiq']) > 0 and vide_ligne_ok,
        article='ISO 13485 §7.5.5',
        exigence='Le produit doit être conservé et conditionné conformément',
        ecart=None if (data['etiq'] and vide_ligne_ok)
              else 'Vide de ligne non effectué ou conditionnement absent',
        action=None if (data['etiq'] and vide_ligne_ok)
               else 'Effectuer vide de ligne et compléter FR39-PSR03'
    ))

    # §8.2.4 — Surveillance produit fini
    pf_ok = (data['pf'] and
             data['pf'].get('visa_rq') and
             data['pf'].get('statut') != 'Bloqué')
    resultats.append(verifier_article(
        conforme=bool(pf_ok),
        article='ISO 13485 §8.2.4',
        exigence='Le produit fini doit être surveillé et mesuré',
        ecart=None if pf_ok else 'Contrôle PF absent ou visa RQ manquant',
        action=None if pf_ok else 'Compléter contrôle PF avec visa RQ'
    ))

    # §8.3 — Maîtrise produit non conforme
    nc_critiques = [x for x in data['nc']
                   if x.get('gravite') == 'Critique'
                   and x.get('statut') == 'Ouverte']
    nc_sans_action = [x for x in data['nc']
                     if not x.get('action_corrective')]
    nc_ok = len(nc_critiques) == 0 and len(nc_sans_action) == 0
    resultats.append(verifier_article(
        conforme=nc_ok,
        article='ISO 13485 §8.3',
        exigence='Le produit NC doit être identifié et maîtrisé',
        ecart=f"{len(nc_critiques)} NC critique(s) ouverte(s), "
              f"{len(nc_sans_action)} sans action" if not nc_ok else None,
        action='Traiter les NC critiques sous 48h' if not nc_ok else None
    ))

    # §8.5.2 — Actions correctives
    nc_fermees = [x for x in data['nc']
                 if x.get('statut') == 'Fermée']
    nc_total = len(data['nc'])
    taux_fermeture = (len(nc_fermees)/nc_total*100
                     if nc_total > 0 else 100)
    resultats.append(verifier_article(
        conforme=taux_fermeture >= 80,
        article='ISO 13485 §8.5.2',
        exigence='Des actions correctives doivent être mises en place',
        ecart=f"Taux fermeture NC : {taux_fermeture:.0f}%"
              if taux_fermeture < 80 else None,
        action='Fermer les NC en cours de traitement' if taux_fermeture < 80 else None
    ))

    return resultats


# ══════════════════════════════════════════════════
# ISO 11135 — Stérilisation ETO
# ══════════════════════════════════════════════════

def audit_iso11135(data):
    resultats = []
    steril = data['steril']

    # Vérifier présence cycle stérilisation
    if not steril:
        of = data['of']
        if of and of.get('destination') == 'Stérilisation MDSI':
            return [verifier_article(
                conforme=False,
                article='ISO 11135',
                exigence='Cycle de stérilisation requis pour ce produit',
                ecart='Aucun cycle stérilisation enregistré',
                action='Enregistrer le cycle MDSI dans PromaTrace'
            )]
        else:
            return []  # Pas de stérilisation requise

    # Température
    temp = steril.get('temperature', 0)
    temp_ok = 53 <= temp <= 57
    resultats.append(verifier_article(
        conforme=temp_ok,
        article='ISO 11135 — Température ETO',
        exigence='Température cycle : 55°C ± 2°C',
        ecart=f"Température enregistrée : {temp}°C" if not temp_ok else None,
        action='Vérifier paramètres stérilisateur MDSI' if not temp_ok else None
    ))

    # Pression
    pres = steril.get('pression', 0)
    pres_ok = 0.7 <= pres <= 0.9
    resultats.append(verifier_article(
        conforme=pres_ok,
        article='ISO 11135 — Pression ETO',
        exigence='Pression cycle : 0.8 bar ± 0.1',
        ecart=f"Pression enregistrée : {pres} bar" if not pres_ok else None,
        action='Vérifier paramètres stérilisateur MDSI' if not pres_ok else None
    ))

    # Concentration ETO
    eto = steril.get('concentration_eto', 0)
    eto_ok = 550 <= eto <= 650
    resultats.append(verifier_article(
        conforme=eto_ok,
        article='ISO 11135 — Concentration ETO',
        exigence='Concentration ETO : 600 mg/L ± 50',
        ecart=f"Concentration enregistrée : {eto} mg/L" if not eto_ok else None,
        action='Vérifier injection ETO stérilisateur' if not eto_ok else None
    ))

    # Quarantaine 48h
    quarantaine_ok = False
    heures_restantes = 0
    if steril.get('date_fin'):
        try:
            fin = datetime.fromisoformat(str(steril['date_fin']))
            fin_quarantaine = fin + timedelta(hours=48)
            quarantaine_ok = datetime.now() >= fin_quarantaine
            if not quarantaine_ok:
                heures_restantes = int(
                    (fin_quarantaine - datetime.now()).total_seconds() / 3600)
        except:
            quarantaine_ok = False

    resultats.append(verifier_article(
        conforme=quarantaine_ok,
        article='ISO 11135 — Quarantaine post-stérilisation',
        exigence='Quarantaine obligatoire : 48h minimum après fin du cycle ETO',
        ecart=f"Quarantaine non terminée — {heures_restantes}h restantes"
              if not quarantaine_ok else None,
        action='Attendre la fin de la quarantaine avant libération'
              if not quarantaine_ok else None
    ))

    return resultats


# ══════════════════════════════════════════════════
# ISO 11737 — Indicateurs biologiques
# ══════════════════════════════════════════════════

def audit_iso11737(data):
    resultats = []
    labo = data['labo']
    steril = data['steril']

    # Si stérilisation requise, bulletin obligatoire
    if steril and not labo:
        return [verifier_article(
            conforme=False,
            article='ISO 11737',
            exigence='Bulletin d\'analyse biologique obligatoire après stérilisation',
            ecart='Bulletin BA06-PSR03 absent',
            action='Effectuer et enregistrer le bulletin BA06-PSR03'
        )]

    if not labo:
        return []

    # Indicateurs J1
    j1_ok = (labo.get('resultats_j1', '') and
             'rouge orange' in labo.get('resultats_j1', '').lower())
    resultats.append(verifier_article(
        conforme=j1_ok,
        article='ISO 11737 — Indicateurs J1',
        exigence='Résultats J1 : Rouge orange (pas de croissance bactérienne)',
        ecart='Résultats J1 non conformes ou absents' if not j1_ok else None,
        action='Vérifier incubation J1 — lot à bloquer si positif' if not j1_ok else None
    ))

    # Indicateurs J2
    j2_ok = (labo.get('resultats_j2', '') and
             'rouge orange' in labo.get('resultats_j2', '').lower())
    resultats.append(verifier_article(
        conforme=j2_ok,
        article='ISO 11737 — Indicateurs J2',
        exigence='Résultats J2 : Rouge orange (confirmation J1)',
        ecart='Résultats J2 non conformes ou absents' if not j2_ok else None,
        action='Vérifier incubation J2 — lot à bloquer si positif' if not j2_ok else None
    ))

    # Décision finale labo
    decision_ok = ('Conforme' in labo.get('decision', '') or
                   'Libération autorisée' in labo.get('decision', ''))
    resultats.append(verifier_article(
        conforme=decision_ok,
        article='ISO 11737 — Décision biologique',
        exigence='Décision : Conforme — Libération autorisée',
        ecart=f"Décision : {labo.get('decision', 'Non renseignée')}"
              if not decision_ok else None,
        action='Bloquer le lot — contacter Chargée CQ' if not decision_ok else None
    ))

    # Visa CQ
    visa_ok = bool(labo.get('visa_cq'))
    resultats.append(verifier_article(
        conforme=visa_ok,
        article='ISO 11737 — Visa Chargée CQ',
        exigence='Bulletin doit être signé par la Chargée CQ',
        ecart='Visa CQ absent' if not visa_ok else None,
        action='Faire signer le bulletin BA06-PSR03' if not visa_ok else None
    ))

    return resultats


# ══════════════════════════════════════════════════
# ISO 15223 — Étiquetage DM
# ══════════════════════════════════════════════════

def audit_iso15223(data):
    resultats = []
    etiq = data['etiq']
    of = data['of']

    if not etiq:
        return [verifier_article(
            conforme=False,
            article='ISO 15223',
            exigence='Contrôle étiquetage obligatoire avant mise en carton',
            ecart='Aucun contrôle étiquettes enregistré',
            action='Compléter fiche FR39-PSR03'
        )]

    dernier_etiq = etiq[-1]

    # Étiquette conforme
    etq_ok = dernier_etiq.get('etiquette') == 'C'
    resultats.append(verifier_article(
        conforme=etq_ok,
        article='ISO 15223 — Conformité étiquette',
        exigence='Étiquette doit mentionner LOT / FAB / UT.AV. / Référence',
        ecart='Étiquette non conforme' if not etq_ok else None,
        action='Vérifier mentions obligatoires sur étiquette' if not etq_ok else None
    ))

    # Quantité sachet
    qs = dernier_etiq.get('qte_sachet', 0)
    qs_ok = qs > 0
    resultats.append(verifier_article(
        conforme=qs_ok,
        article='ISO 15223 — Quantité par sachet',
        exigence='Quantité par sachet doit être vérifiée et enregistrée',
        ecart='Quantité sachet non renseignée' if not qs_ok else None,
        action='Renseigner quantité par sachet dans FR39' if not qs_ok else None
    ))

    # Vide de ligne
    vl_ok = dernier_etiq.get('vide_ligne') == 'Oui'
    resultats.append(verifier_article(
        conforme=vl_ok,
        article='ISO 15223 — Vide de ligne',
        exigence='Vide de ligne obligatoire avant tout nouveau conditionnement',
        ecart='Vide de ligne non effectué' if not vl_ok else None,
        action='Effectuer et valider le vide de ligne' if not vl_ok else None
    ))

    return resultats


# ══════════════════════════════════════════════════
# ISO 14971 — Gestion des risques
# ══════════════════════════════════════════════════

def audit_iso14971(data):
    resultats = []
    nc = data['nc']

    # Score de risque NC
    score_risque = 0
    for n in nc:
        if n.get('gravite') == 'Critique':
            score_risque += 40
        elif n.get('gravite') == 'Majeure':
            score_risque += 20
        elif n.get('gravite') == 'Mineure':
            score_risque += 5

    risque_acceptable = score_risque < 40
    resultats.append(verifier_article(
        conforme=risque_acceptable,
        article='ISO 14971 — Score de risque',
        exigence='Le risque résiduel doit être réduit à un niveau acceptable',
        ecart=f"Score de risque élevé : {score_risque}" if not risque_acceptable else None,
        action='Traiter les NC critiques pour réduire le risque' if not risque_acceptable else None
    ))

    # Actions correctives documentées
    nc_avec_action = [x for x in nc if x.get('action_corrective')]
    ac_ok = len(nc_avec_action) == len(nc) if nc else True
    resultats.append(verifier_article(
        conforme=ac_ok,
        article='ISO 14971 — Actions correctives',
        exigence='Chaque NC doit avoir une action corrective documentée',
        ecart=f"{len(nc)-len(nc_avec_action)} NC sans action corrective"
              if not ac_ok else None,
        action='Documenter les actions correctives manquantes' if not ac_ok else None
    ))

    # NC critiques fermées
    nc_crit = [x for x in nc if x.get('gravite') == 'Critique']
    nc_crit_fermees = [x for x in nc_crit if x.get('statut') == 'Fermée']
    crit_ok = len(nc_crit_fermees) == len(nc_crit) if nc_crit else True
    resultats.append(verifier_article(
        conforme=crit_ok,
        article='ISO 14971 — NC critiques fermées',
        exigence='Toutes les NC critiques doivent être traitées et fermées',
        ecart=f"{len(nc_crit)-len(nc_crit_fermees)} NC critique(s) non fermée(s)"
              if not crit_ok else None,
        action='Fermer les NC critiques sous 48h' if not crit_ok else None
    ))

    return resultats


# ══════════════════════════════════════════════════
# AUDIT COMPLET — Toutes normes
# ══════════════════════════════════════════════════

def audit_complet_lot(lot_num, conn):
    """
    Audit complet d'un lot selon toutes
    les normes applicables chez Promamec
    """

    # Récupérer toutes les données
    data = get_all_data_lot(lot_num, conn)

    if not data['of']:
        return {
            'lot': lot_num,
            'erreur': f"Lot {lot_num} non trouvé dans la base de données"
        }

    # Auditer chaque norme
    resultats_13485 = audit_iso13485(data)
    resultats_11135 = audit_iso11135(data)
    resultats_11737 = audit_iso11737(data)
    resultats_15223 = audit_iso15223(data)
    resultats_14971 = audit_iso14971(data)

    # Calculer scores
    def score_norme(resultats):
        if not resultats:
            return 100
        conformes = sum(1 for r in resultats if r['conforme'])
        return round(conformes / len(resultats) * 100)

    scores = {
        'ISO_13485': score_norme(resultats_13485),