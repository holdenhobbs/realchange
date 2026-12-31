"""What can be compared. The Census Bureau says each can be compared between the two periods, poverty with caution."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Topic:
    title: str
    table: str          # survey table
    part: tuple         # table lines added up for the top of the percentage
    total: tuple        # table lines added up for the bottom
    weight: str         # what cut areas are divided by: people or homes
    note: str = ""


TOPICS = {
    "poverty": Topic("People below the poverty line", "c17002", (2, 3), (1,), "people",
                     "The Census Bureau advises caution comparing poverty across periods, because economic conditions differ."),
    "renters": Topic("Homes that are rented", "b25003", (3,), (1,), "homes"),
    "rent_burden": Topic("Renters paying 30% or more of income in rent", "b25070", (7, 8, 9, 10), tuple(range(2, 11)), "homes"),
    "college": Topic("Adults 25+ with a bachelor's degree", "b15003", (22, 23, 24, 25), (1,), "people"),
    "no_car": Topic("Homes without a vehicle", "b25044", (3, 10), (1,), "homes"),
    "over_65": Topic("People 65 and older", "b01001", (*range(20, 26), *range(44, 50)), (1,), "people"),
    "under_18": Topic("People under 18", "b01001", (3, 4, 5, 6, 27, 28, 29, 30), (1,), "people"),
}
