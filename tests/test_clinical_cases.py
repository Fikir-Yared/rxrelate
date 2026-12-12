"""Golden clinical cases: well-documented interactions the graph must find (and noise it must not raise).

Run:  pytest -q
"""
import os
import tempfile
from pathlib import Path

import pytest

from rxrelate.build import build
from rxrelate.engine import RxRelate, score


@pytest.fixture(scope="module")
def rx():
    tmp = Path(tempfile.mkdtemp()) / "test.rl"
    build(tmp, quiet=True)
    r = RxRelate(tmp)
    yield r
    r.close()


def check(rx, products, conditions=()):
    with rx.what_if():
        rx.create_patient("pt_test", "test", [f"p_{p}" if not p.startswith("p_") else p for p in products], list(conditions))
        return rx.analyze("pt_test")


def has(findings, lens, *words, severity=None):
    for f in findings:
        if f["lens"] == lens and all(w.lower() in (f["title"] + " " + f["detail"]).lower() for w in words):
            if severity is None or f["severity"] == severity:
                return f
    return None


# ---- hidden mechanisms (enzyme / transporter / renal / absorption paths) -------
@pytest.mark.parametrize("products,words,sev", [
    (["simvastatin", "clarithromycin"], ["Clarithromycin → Simvastatin"], "critical"),        # rhabdomyolysis
    (["colchicine", "clarithromycin"], ["Clarithromycin → Colchicine"], "critical"),          # fatal colchicine toxicity
    (["warfarin", "fluconazole"], ["Fluconazole → Warfarin", "CYP2C9"], "major"),
    (["clopidogrel", "omeprazole"], ["Omeprazole → Clopidogrel", "prodrug"], "major"),        # Plavix boxed warning
    (["tamoxifen", "paroxetine"], ["Paroxetine → Tamoxifen"], "critical"),                    # endoxifen not formed
    (["azathioprine", "allopurinol"], ["Allopurinol → Azathioprine", "Xanthine"], "critical"),
    (["lithium", "hydrochlorothiazide"], ["Hydrochlorothiazide → Lithium"], "critical"),
    (["theophylline", "ciprofloxacin"], ["Ciprofloxacin → Theophylline"], "major"),
    (["ciprofloxacin", "antacid_almg"], ["absorption"], "major"),
    (["digoxin", "amiodarone"], ["Amiodarone → Digoxin", "P-glycoprotein"], "major"),
    (["lamotrigine", "valproate"], ["Valproate → Lamotrigine"], "major"),
    (["ethinylestradiol", "rifampicin"], ["Rifampicin → Combined oral contraceptive"], "major"),
])
def test_mechanisms(rx, products, words, sev):
    f = check(rx, products)
    assert has(f, "mechanism", *words, severity=sev), [(x["severity"], x["title"]) for x in f]


def test_coformulated_booster_is_not_an_interaction(rx):
    f = check(rx, ["p_paxlovid"])
    assert not has(f, "mechanism", "Ritonavir → Nirmatrelvir")


def test_paxlovid_day(rx):
    f = check(rx, ["p_paxlovid", "simvastatin", "apixaban"])
    assert has(f, "mechanism", "Ritonavir → Simvastatin", severity="critical")
    assert has(f, "mechanism", "Ritonavir → Apixaban", severity="major")


# ---- additive effects --------------------------------------------------------
def test_opioid_benzodiazepine_is_critical(rx):
    assert has(check(rx, ["oxycodone", "diazepam"]), "additive", "CNS", severity="critical")


def test_serotonin_ssri_tramadol(rx):
    assert has(check(rx, ["sertraline", "tramadol"]), "additive", "Serotonin", severity="major")


def test_pk_amplifies_pd(rx):
    # fluoxetine both adds serotonergic load AND blocks CYP2D6 clearance of dextromethorphan
    f = has(check(rx, ["fluoxetine", "dextromethorphan"]), "additive", "Serotonin")
    assert f and f["severity"] == "critical" and "level raised by Fluoxetine" in f["detail"]


def test_two_known_qt_drugs(rx):
    assert has(check(rx, ["citalopram", "clarithromycin"]), "additive", "QT", severity="major")


def test_single_drug_never_additive_except_acb(rx):
    f = check(rx, ["warfarin"])
    assert not [x for x in f if x["lens"] == "additive"]


# ---- syndromes, duplicates, cascades, drug-disease ------------------------
def test_triple_whammy(rx):
    assert has(check(rx, ["p_hyzaar", "ibuprofen"]), "syndromes", "Triple whammy")
    assert not has(check(rx, ["losartan", "ibuprofen"]), "syndromes", "Triple whammy")


def test_nitrate_pde5(rx):
    assert has(check(rx, ["isosorbide_mononitrate", "sildenafil"]), "syndromes", "PDE-5", severity="critical")


def test_hidden_paracetamol(rx):
    assert has(check(rx, ["p_panadol_night", "p_cocodamol"]), "duplicates", "Paracetamol is in 2 products", severity="major")


def test_cascade_ccb_oedema_diuretic(rx):
    assert has(check(rx, ["amlodipine", "furosemide"]), "cascades", "Amlodipine", "Furosemide")


def test_cascade_justified_by_diagnosis_is_downgraded(rx):
    plain = has(check(rx, ["amlodipine", "furosemide"]), "cascades", "Amlodipine")
    hf = has(check(rx, ["amlodipine", "furosemide"], ["c_heart_failure"]), "cascades", "Amlodipine")
    assert plain["severity"] == "moderate" and hf["severity"] == "minor"


def test_levodopa_metoclopramide_cascade_is_harmful(rx):
    f = check(rx, ["levodopa", "metoclopramide"], ["c_parkinsonism"])
    assert has(f, "cascades", "Levodopa", "Metoclopramide", severity="major")
    assert has(f, "disease", "Metoclopramide in Parkinsonism", severity="critical")


def test_drug_disease_via_effect(rx):
    assert has(check(rx, ["diphenhydramine", "oxybutynin"], ["c_dementia"]), "disease", "Dementia")


# ---- tools -------------------------------------------------------------------
def test_fuzzy_brand_resolution(rx):
    assert rx.resolve("klacid")[0]["name"] == "Clarithromycin"
    assert rx.resolve("simvastatn")[0]["name"] == "Simvastatin"
    assert rx.resolve("augmentin")[0]["id"] == "p_augmentin"


def test_symptom_detective_finds_amplified_cause(rx):
    r = rx.symptom("pt_fatima", "muscle pain")
    top = r["suspects"][0]
    assert top["drug"] == "Simvastatin" and top["amps"][0]["name"] == "Clarithromycin"


def test_what_if_rolls_back(rx):
    before = score(rx.analyze("pt_fatima"))
    alt = rx.alternatives("pt_fatima", "clarithromycin")
    assert alt["options"][0]["score"] < before
    assert alt["options"][0]["name"] in {"Amoxicillin", "Doxycycline"}
    assert score(rx.analyze("pt_fatima")) == before  # nothing persisted


def test_read_only_guard(rx):
    with pytest.raises(PermissionError):
        rx.read_only_query("MATCH (n) DETACH DELETE n")


def test_demo_store_is_committed():
    store = Path(__file__).resolve().parent.parent / "store" / "rxrelate.rl"
    assert store.exists() and store.stat().st_size > 100_000
