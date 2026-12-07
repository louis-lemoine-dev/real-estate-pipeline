"""The Toulon neighbourhoods the model may name (roadmap 5.3.0 and 5.4.4).

A copy of the owner's Notion "Quartiers" database: the "Quartier" title and its
"Alias / Secteurs" spellings, 22 areas, all in Toulon (read on 5 Dec 2026,
after 5.3.0 completed the list). It is kept in code because reading Notion at
run time would need a Notion key, which is Phase 6 work.

**When a quarter is added or renamed in Notion, update this list too.** A name
missing here means the model can only answer "unknown" for that area.
"""

from __future__ import annotations

from real_estate_pipeline.insights.prompt import Quartier

TOULON_QUARTIERS: tuple[Quartier, ...] = (
    Quartier(
        "(Le) Temple / Bon Rencontre", ("Le Temple", "Temple", "Bon Rencontre", "Bonne Rencontre")
    ),
    Quartier("Bas Faron", ("Faron (bas)",)),
    Quartier("Brunet / Claret / Siblas", ("Brunet", "Claret", "Siblas", "Le Claret")),
    Quartier("Cap Brun / La Mitre", ("Cap Brun", "La Mitre", "Mitre")),
    Quartier(
        "Centre-Ville",
        (
            "Centre Ville",
            "Centre-Ville de Toulon",
            "Opéra",
            "Opera",
            "Place de l'Opéra",
            "Place Puget",
            "Place Victor Hugo",
        ),
    ),
    Quartier("Chalucet / La Loubière", ("Chalucet", "La Loubière", "Loubière", "Hôpital Chalucet")),
    Quartier("Champ de Mars", ("Champ de Mars", "Le Champ de Mars")),
    Quartier("Forgentier"),
    Quartier("Haute-Ville", ("Haute Ville", "Vieille Ville", "Vieux Toulon", "Centre ancien")),
    Quartier("La Barentine", ("Barentine",)),
    Quartier("La Palasse"),
    Quartier("La Rode"),
    Quartier("La Serinette / La Barre", ("La Serinette", "Serinette", "La Barre")),
    Quartier("Le Mourillon", ("Mourillon", "Lamalgue", "La Malgue", "Plages du Mourillon")),
    Quartier("Les Routes / Valbertrand", ("Les Routes", "Valbertrand", "La Valbertrand")),
    Quartier("Pont-du-Las", ("Pont du Las", "Le Pont du Las")),
    Quartier(
        "Port de Toulon / Le Port Marchand",
        ("Port de Toulon", "Le Port", "Port Marchand", "Vieux Port", "Quai Cronstadt"),
    ),
    Quartier("Pré Sandin", ("Pre Sandin",)),
    Quartier("Saint Roch", ("Saint-Roch", "St Roch")),
    Quartier("Saint-Jean-du-Var", ("Saint Jean du Var", "St Jean du Var", "Saint-Jean")),
    Quartier("Valbourdin"),
    Quartier("Vert Coteau"),
)
