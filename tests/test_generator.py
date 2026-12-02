from decimal import Decimal

from erp_migration_validator.generator import (
    ID_BASE,
    GeneratorConfig,
    generate,
    iban_check_digits,
    is_valid_iban,
)

SMALL = GeneratorConfig(seed=7, customers=40, products=24, invoices=120)


def test_known_valid_iban():
    assert is_valid_iban("ES80 2310 0001 1800 0001 2345")  # real-format example from the demo
    assert not is_valid_iban("aaa")
    assert iban_check_digits("DE", "370400440532013000") == "89"  # public ECB-style example


def test_same_seed_same_data():
    assert generate(SMALL) == generate(SMALL)


def test_different_seed_different_data():
    other = GeneratorConfig(seed=8, customers=40, products=24, invoices=120)
    assert generate(SMALL) != generate(other)


def test_counts_and_id_range():
    rows = generate(SMALL)
    assert len(rows["llx_societe"]) == 40
    assert len(rows["llx_product"]) == 24
    assert len(rows["llx_facture"]) == 120
    assert all(r["rowid"] >= ID_BASE for table in rows.values() for r in table)


def test_data_is_clean():
    rows = generate(SMALL)
    names = [r["nom"] for r in rows["llx_societe"]]
    assert len(names) == len(set(names)), "duplicate customer names"
    assert all(r["email"] for r in rows["llx_societe"]), "empty e-mail"
    assert all(is_valid_iban(r["iban_prefix"]) for r in rows["llx_societe_rib"])

    customers = {r["rowid"] for r in rows["llx_societe"]}
    products = {r["rowid"] for r in rows["llx_product"]}
    invoices = {r["rowid"] for r in rows["llx_facture"]}
    payments = {r["rowid"] for r in rows["llx_paiement"]}
    assert all(r["fk_soc"] in customers for r in rows["llx_facture"])
    assert all(r["fk_soc"] in customers for r in rows["llx_societe_rib"])
    assert all(
        r["fk_facture"] in invoices and r["fk_product"] in products for r in rows["llx_facturedet"]
    )
    assert all(
        r["fk_facture"] in invoices and r["fk_paiement"] in payments
        for r in rows["llx_paiement_facture"]
    )


def test_totals_add_up():
    rows = generate(SMALL)
    lines: dict[int, list[dict]] = {}
    for line in rows["llx_facturedet"]:
        lines.setdefault(line["fk_facture"], []).append(line)
    paid: dict[int, Decimal] = {}
    for link in rows["llx_paiement_facture"]:
        paid[link["fk_facture"]] = paid.get(link["fk_facture"], Decimal(0)) + link["amount"]
    for inv in rows["llx_facture"]:
        assert inv["total_ht"] == sum(line["total_ht"] for line in lines[inv["rowid"]])
        assert inv["total_ttc"] == inv["total_ht"] + inv["total_tva"]
        assert paid.get(inv["rowid"], Decimal(0)) <= inv["total_ttc"]
        assert (inv["paye"] == 1) == (paid.get(inv["rowid"]) == inv["total_ttc"])
    pay_totals = {r["rowid"]: r["amount"] for r in rows["llx_paiement"]}
    linked = {}
    for link in rows["llx_paiement_facture"]:
        linked[link["fk_paiement"]] = link["amount"]
    assert linked == pay_totals


def test_references_are_unique_and_do_not_clash_with_demo_prefixes():
    rows = generate(SMALL)
    for table in ("llx_facture", "llx_paiement", "llx_product"):
        refs = [r["ref"] for r in rows[table]]
        assert len(refs) == len(set(refs))
    assert all(r["ref"].startswith("INV") for r in rows["llx_facture"])
    assert all(r["ref"].startswith("PMT") for r in rows["llx_paiement"])
