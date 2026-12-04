"""Tests for the two languages (task 4.2.9a): dashboard/i18n.py and dashboard/formatting.py.

Pure functions, no app and no database. French runs inside `i18n.use("fr")`; outside
it the language is English, as in a run where nothing chose French.
"""

from __future__ import annotations

import re
from datetime import date

import formatting as fmt
import i18n
import pytest

NNBSP = " "  # narrow no-break space: French thousands separator
NBSP = " "


# --- The catalogue -----------------------------------------------------------------


@pytest.mark.parametrize("key", sorted(i18n.TEXTS))
def test_every_text_has_both_languages_with_the_same_placeholders(key):
    english, french = i18n.TEXTS[key]
    assert english.strip() and french.strip()
    placeholders = re.compile(r"\{(\w+)\}")
    assert sorted(placeholders.findall(english)) == sorted(placeholders.findall(french))


@pytest.mark.parametrize("key", sorted(i18n.TEXTS))
def test_french_guillemets_hold_their_words_with_no_break_spaces(key):
    # "« Échantillon faible »" must not break after « or before ».
    french = i18n.TEXTS[key][1]
    assert french.count("«") == french.count(f"«{NBSP}")
    assert french.count("»") == french.count(f"{NBSP}»")


def test_t_reads_the_current_language_and_fills_placeholders():
    assert i18n.t("sold.card.change", year=2024) == "Change vs 2024"
    with i18n.use("fr"):
        assert i18n.t("sold.card.change", year=2024) == "Évolution vs 2024"
    assert i18n.t("frame.nav.compare") == "Asking versus sold"  # back to English after
    with i18n.use("fr"):
        assert i18n.t("frame.nav.compare") == "Affiché vs Vendu"  # Louis's wording


def test_core_terms_agreed_with_louis():
    agreed = {
        "frame.nav.sold": "Prix de vente",
        "frame.nav.asking": "Prix affichés",
        "frame.nav.check": "Évaluer un prix",
        "frame.nav.opportunities": "Opportunités",
        "sold.card.median": "Prix médian au\u00a0m²",
        "sold.card.range": "Fourchette courante (25e–75e)",
        "common.low_sample": "Échantillon faible",
    }
    with i18n.use("fr"):
        assert {key: i18n.t(key) for key in agreed} == agreed


# --- Choosing the language ---------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "browser", "expected"),
    [
        ("fr", "en-US", "fr"),  # the address wins over the browser
        ("en", "fr-FR", "en"),
        (" FR ", None, "fr"),  # spaces and capitals forgiven
        (None, "fr-CH", "fr"),  # Swiss French browser
        (None, "fr", "fr"),
        (None, "de-CH", "en"),  # any other language: English
        (None, None, "en"),
        ("de", "fr-FR", "fr"),  # an unknown ?lang= is ignored, the browser decides
        ("", None, "en"),
    ],
)
def test_resolve_language(query, browser, expected):
    assert i18n.resolve_language(query, browser) == expected


def test_set_language_refuses_an_unknown_language():
    with pytest.raises(ValueError, match="Unknown language 'de'"):
        i18n.set_language("de")
    with pytest.raises(ValueError, match="Unknown language"), i18n.use("de"):
        pass


def test_use_restores_the_previous_language():
    assert i18n.language() == "en"
    with i18n.use("fr"):
        assert i18n.is_french()
        with i18n.use("en"):
            assert not i18n.is_french()
        assert i18n.is_french()
    assert i18n.language() == "en"


# --- Grammar -----------------------------------------------------------------------


def test_count_noun_singular_and_plural_in_each_language():
    assert [i18n.count_noun(n, "sale") for n in (0, 1, 2)] == ["0 sales", "1 sale", "2 sales"]
    with i18n.use("fr"):
        # French keeps the singular for 0 and 1.
        assert [i18n.count_noun(n, "sale") for n in (0, 1, 2)] == [
            "0 vente",
            "1 vente",
            "2 ventes",
        ]
        assert i18n.count_noun(2582, "sale", f"2{NNBSP}582") == f"2{NNBSP}582 ventes"
        assert i18n.count_noun(3, "year") == "3 années"
        assert i18n.count_noun(2, "quarter") == "2 trimestres"
        assert i18n.count_noun(2, "month") == "2 mois"


def test_place_puts_the_commune_where_each_language_wants_it():
    assert i18n.place("Toulon", "apartment") == "Toulon apartments"
    with i18n.use("fr"):
        assert i18n.place("Toulon", "apartment") == "appartements à Toulon"
        assert i18n.place("La Garde", "house") == "maisons à La Garde"
        assert i18n.place("Le Pradet", "house") == "maisons au Pradet"  # à + le = au
        assert i18n.place("Le Revest-les-Eaux", "apartment") == "appartements au Revest-les-Eaux"
    assert i18n.in_commune("Les Arcs") == "aux Arcs"  # à + les = aux


def test_segment_words_in_each_language():
    assert [i18n.segment_label(s) for s in i18n.SEGMENTS] == ["Apartment", "House"]
    with i18n.use("fr"):
        assert [i18n.segment_label(s) for s in i18n.SEGMENTS] == ["Appartement", "Maison"]
        assert i18n.segment_plural("house") == "maisons"


# --- Numbers and dates -------------------------------------------------------------


def test_english_formats_are_unchanged():
    assert fmt.number(2691.6) == "2,692"
    assert fmt.euros(2691.6) == "2,692 €"
    assert fmt.euro_range(2123.3, 3414.6) == "2,123 – 3,415 €"
    assert fmt.percent(15.24) == "+15.2 %"
    assert fmt.percent(-3.84) == "-3.8 %"
    assert fmt.short_date(date(2025, 12, 31)) == "31 Dec 2025"
    assert fmt.short_date(date(2025, 1, 1)) == "1 Jan 2025"


def test_french_formats_use_french_separators_and_no_break_spaces():
    with i18n.use("fr"):
        assert fmt.number(2691.6) == f"2{NNBSP}692"
        assert fmt.number(1234567.891, decimals=2) == f"1{NNBSP}234{NNBSP}567,89"
        assert fmt.euros(2691.6) == f"2{NNBSP}692{NBSP}€"
        assert fmt.euro_range(2123.3, 3414.6) == f"2{NNBSP}123 – 3{NNBSP}415{NBSP}€"
        assert fmt.percent(15.24) == f"+15,2{NBSP}%"
        assert fmt.percent(-3.84) == f"-3,8{NBSP}%"
        assert fmt.percent(0.0, decimals=0) == f"+0{NBSP}%"


def test_missing_values_show_a_dash_in_both_languages():
    for code in ("en", "fr"):
        with i18n.use(code):
            assert fmt.euros(None) == fmt.euros(float("nan")) == "—"
            assert fmt.euro_range(None, 1.0) == fmt.euro_range(1.0, float("nan")) == "—"
            assert fmt.percent(None) == fmt.percent(float("nan")) == "—"


def test_french_dates_use_french_months_and_1er():
    with i18n.use("fr"):
        assert fmt.short_date(date(2025, 12, 31)) == "31 déc. 2025"
        assert fmt.short_date(date(2025, 1, 1)) == "1er janv. 2025"
        assert fmt.month_year(date(2025, 8, 1)) == "août 2025"
        assert fmt.long_month_year(date(2026, 2, 1)) == "février 2026"
        assert fmt.window_dates(date(2025, 1, 1), date(2025, 12, 31)) == "1er janv. – 31 déc. 2025"
        assert fmt.window_period(date(2025, 7, 1), date(2025, 12, 31)) == "juil. – déc. 2025"
        assert fmt.window_period(date(2024, 1, 1), date(2025, 12, 31)) == "2024 – 2025"


def test_each_month_table_has_twelve_distinct_months():
    for table in (fmt.MONTHS_SHORT, fmt.MONTHS_LONG):
        for months in table.values():
            assert len(months) == len(set(months)) == 12


def test_chart_locale_follows_the_language():
    english = fmt.chart_locale().to_dict()
    assert english["number"]["thousands"] == ","
    assert english["time"]["shortMonths"][11] == "Dec"
    with i18n.use("fr"):
        french = fmt.chart_locale().to_dict()
    assert french["number"] == {
        "decimal": ",",
        "thousands": NNBSP,
        "grouping": [3],
        "currency": ["", f"{NBSP}€"],
    }
    assert french["time"]["shortMonths"][11] == "déc."
    assert french["time"]["months"][0] == "janvier"


def test_of_place_and_within_in_each_language():
    assert i18n.of_place("Toulon", "apartment") == "Toulon apartments"
    assert i18n.of_place("Toulon", "apartment", 1) == "Toulon apartment"
    assert i18n.within("Toulon") == "within Toulon"
    with i18n.use("fr"):
        assert i18n.of_place("Toulon", "apartment") == "d'appartements à Toulon"  # de + a
        assert i18n.of_place("Le Pradet", "house") == "de maisons au Pradet"
        assert i18n.of_place("Toulon", "apartment", 1) == "d'appartements à Toulon"
        assert i18n.within("Les Arcs") == "aux Arcs"


def test_m2_and_french_units_are_held_to_what_comes_before():
    # "m²" never starts a line (both languages); in French, € and % stay with their number.
    assert i18n.t("sold.card.median") == f"Median price per{NBSP}m²"
    assert i18n.t("check.per_m2", amount="2,823") == f"2,823 € per{NBSP}m²"  # English € as is
    with i18n.use("fr"):
        assert i18n.t("sold.card.median") == f"Prix médian au{NBSP}m²"
        assert i18n.t("check.per_m2", amount="2 823") == f"2 823{NBSP}€ le{NBSP}m²"
        assert i18n.t("sold.change.since", percent="+3,2 %", year=2024) == (
            f"+3,2{NBSP}% depuis 2024"
        )
    for code in ("en", "fr"):
        with i18n.use(code):
            assert all(
                " m²" not in i18n.t(key) for key in i18n.TEXTS if "{" not in i18n.TEXTS[key][0]
            )
