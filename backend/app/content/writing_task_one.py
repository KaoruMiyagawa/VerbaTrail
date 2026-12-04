"""Original, fictional Academic Task 1 datasets. Published chart versions are immutable."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class ChartSeries(BaseModel):
    label: str
    values: tuple[int, ...]


class WritingChart(BaseModel):
    kind: Literal["line", "bar", "table"]
    title: str
    unit: str
    categories: tuple[str, ...]
    series: tuple[ChartSeries, ...]


class AcademicChartTask(BaseModel):
    model_config = ConfigDict(frozen=True)

    task_id: str
    version: str
    chart: WritingChart
    introduction: str

    @property
    def prompt(self) -> str:
        return (self.introduction + " Summarise the information by selecting and reporting the main features, "
                "and make comparisons where relevant.")


def chart_task(task_id, kind, title, unit, years, introduction, *series):
    return AcademicChartTask(
        task_id=task_id, version=f"{task_id}-v1", introduction=introduction,
        chart=WritingChart(kind=kind, title=title, unit=unit, categories=years,
                           series=tuple(ChartSeries(label=label, values=values) for label, values in series)),
    )


TASK_ONE = (
    chart_task("bus-pass-use", "line", "Weekly use of local bus passes", "%",
        ("2016", "2018", "2020", "2022", "2024"),
        "The line graph shows the percentage of registered pass holders who travelled at least once in a typical week on three local bus routes.",
        ("City Loop", (24, 29, 35, 41, 48)), ("Harbour Link", (43, 42, 40, 37, 36)),
        ("Garden Shuttle", (16, 18, 17, 19, 20))),
    chart_task("library-visits", "line", "Annual visits to local libraries", "thousand visits",
        ("2017", "2019", "2021", "2023", "2025"),
        "The line graph shows the annual number of visits to three libraries in a fictional town.",
        ("Market Library", (65, 61, 59, 53, 49)), ("Riverside Library", (28, 34, 43, 54, 61)),
        ("Hill Library", (37, 36, 39, 38, 40))),
    chart_task("water-use", "bar", "Daily household water use", "litres per person",
        ("2015", "2019", "2023"),
        "The bar chart compares average daily household water use per person in three districts.",
        ("Westbank", (148, 131, 112)), ("Oakfield", (96, 103, 115)),
        ("Stonebridge", (125, 123, 122))),
    chart_task("repair-workshops", "bar", "Completed repairs at community workshops", "repairs",
        ("2018", "2021", "2024"),
        "The bar chart compares the number of completed repairs reported by three community workshops.",
        ("Harper Workshop", (52, 79, 103)), ("Elm Workshop", (74, 84, 91)),
        ("Bridge Workshop", (89, 70, 58))),
    chart_task("market-travel", "table", "Visitors travelling to local markets by bicycle", "%",
        ("2012", "2016", "2020", "2024"),
        "The table shows the percentage of visitors who cycled to each of three local markets.",
        ("Mill Market", (14, 18, 22, 28)), ("Orchard Market", (31, 29, 25, 23)),
        ("Station Market", (19, 20, 20, 21))),
    chart_task("ferry-journeys", "table", "Average ferry journey lengths", "minutes",
        ("2014", "2020", "2026"),
        "The table shows the average journey time of three fictional ferry services, measured in minutes.",
        ("Beacon Ferry", (46, 40, 33)), ("Cove Ferry", (31, 32, 28)),
        ("Island Ferry", (55, 51, 49))),
)
