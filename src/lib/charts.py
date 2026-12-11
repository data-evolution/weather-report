"""Scientific chart generation for the normalized NOAA report."""

from __future__ import annotations

from pathlib import Path
import requests

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import matplotlib.tri as tri

STATE_GEOJSON_URL = "https://raw.githubusercontent.com/PublicaMundi/MappingAPI/master/data/geojson/us-states.json"
NORTHEAST_STATES = {
    "Maine", "New Hampshire", "Vermont", "Massachusetts", "Rhode Island",
    "Connecticut", "New York", "New Jersey", "Pennsylvania",
}


def _draw_state_outlines(ax) -> None:
    """Draw state boundaries over the interpolated pressure field."""
    try:
        states = requests.get(STATE_GEOJSON_URL, timeout=30).json()["features"]
    except requests.RequestException:
        return
    for feature in states:
        if feature["properties"].get("name") not in NORTHEAST_STATES:
            continue
        geometry = feature["geometry"]
        polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
        for polygon in polygons:
            ring = polygon[0]
            ax.plot(
                [point[0] for point in ring],
                [point[1] for point in ring],
                color="#243747",
                linewidth=0.8,
                alpha=0.85,
                zorder=3,
            )


def _times(city_report: dict):
    return [period["time"] for period in city_report["periods"]]


def create_charts(report: dict, output_dir: Path) -> list[str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    charts = []

    fig, ax = plt.subplots(figsize=(12, 6), constrained_layout=True)
    for city in report["cities"]:
        periods = city["periods"]
        times = [mdates.datestr2num(period["time"]) for period in periods]
        values = [period["temperature_f"] for period in periods]
        ax.plot(times, values, "-", linewidth=1.8, label=city["city"])
    ax.set_title("Northeast hourly temperature forecast")
    ax.set_ylabel("Temperature (°F)")
    ax.set_xlabel("Forecast time (local to each NWS forecast point)")
    ax.grid(True, alpha=0.25)
    ax.legend(ncol=3)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d\n%H:%M"))
    path = output_dir / "temperature-forecast"
    fig.savefig(path.with_suffix(".svg"), metadata={"Source": "NOAA National Weather Service"})
    fig.savefig(path.with_suffix(".png"), dpi=180, metadata={"Software": "Matplotlib", "Source": "NOAA National Weather Service"})
    plt.close(fig)
    charts.extend([path.with_suffix(".svg").name, path.with_suffix(".png").name])

    fig, ax = plt.subplots(figsize=(12, 5), constrained_layout=True)
    for city in report["cities"]:
        periods = city["periods"]
        times = [mdates.datestr2num(period["time"]) for period in periods]
        values = [period["precipitation_probability"] or 0 for period in periods]
        ax.plot(times, values, "-", linewidth=1.5, label=city["city"])
    ax.set_title("Northeast hourly probability of precipitation")
    ax.set_ylabel("Probability (%)")
    ax.set_xlabel("Forecast time")
    ax.set_ylim(0, 100)
    ax.grid(True, alpha=0.25)
    ax.legend(ncol=3)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d\n%H:%M"))
    path = output_dir / "precipitation-probability"
    fig.savefig(path.with_suffix(".svg"), metadata={"Source": "NOAA National Weather Service"})
    fig.savefig(path.with_suffix(".png"), dpi=180, metadata={"Software": "Matplotlib", "Source": "NOAA National Weather Service"})
    plt.close(fig)
    charts.extend([path.with_suffix(".svg").name, path.with_suffix(".png").name])

    pressure_cities = [city for city in report["cities"] if city.get("barometric_pressure_hpa") is not None]
    if pressure_cities:
        high = max(pressure_cities, key=lambda city: city["barometric_pressure_hpa"])
        low = min(pressure_cities, key=lambda city: city["barometric_pressure_hpa"])
        fig, ax = plt.subplots(figsize=(11, 8), constrained_layout=True)
        ax.set_xlim(-81.5, -66)
        ax.set_ylim(39, 48)
        ax.set_xlabel("Longitude (°)")
        ax.set_ylabel("Latitude (°)")
        ax.set_title("Northeast surface pressure heat map from NOAA data")
        ax.grid(True, alpha=0.25)
        longitudes = [city["longitude"] for city in pressure_cities]
        latitudes = [city["latitude"] for city in pressure_cities]
        pressures = [city["barometric_pressure_hpa"] for city in pressure_cities]
        triangulation = tri.Triangulation(longitudes, latitudes)
        heatmap = ax.tricontourf(triangulation, pressures, levels=12, cmap="coolwarm", alpha=0.72)
        _draw_state_outlines(ax)
        colorbar = fig.colorbar(heatmap, ax=ax, pad=0.02)
        colorbar.set_label("Surface pressure (hPa)")
        for city in pressure_cities:
            ax.scatter(city["longitude"], city["latitude"], color="#263746", edgecolor="white", linewidth=0.7, s=28, zorder=3)
        ax.scatter(high["longitude"], high["latitude"], marker="o", s=420, color="#2f6fb0", edgecolor="white", linewidth=1.2, zorder=4)
        ax.scatter(low["longitude"], low["latitude"], marker="o", s=420, color="#b94b52", edgecolor="white", linewidth=1.2, zorder=4)
        ax.text(high["longitude"], high["latitude"], "H", color="white", weight="bold", ha="center", va="center", fontsize=16, zorder=5)
        ax.text(low["longitude"], low["latitude"], "L", color="white", weight="bold", ha="center", va="center", fontsize=16, zorder=5)
        path = output_dir / "us-pressure-snapshot"
        fig.savefig(path.with_suffix(".svg"), metadata={"Source": "NOAA National Weather Service"})
        fig.savefig(path.with_suffix(".png"), dpi=180, metadata={"Software": "Matplotlib", "Source": "NOAA National Weather Service"})
        plt.close(fig)
        charts.extend([path.with_suffix(".svg").name, path.with_suffix(".png").name])

    precipitation_cities = []
    for city in report["cities"]:
        descriptions = " ".join(period["short_forecast"] for period in city["periods"][:24]).lower()
        if any(word in descriptions for word in ("snow", "sleet", "flurr", "wintry", "freezing")):
            kind = "Snow / wintry"
        elif any(word in descriptions for word in ("rain", "shower", "drizzle")):
            kind = "Rain"
        else:
            kind = "No precipitation signal"
        precipitation_cities.append((city, kind))
    fig, ax = plt.subplots(figsize=(11, 8), constrained_layout=True)
    ax.set_xlim(-81.5, -66)
    ax.set_ylim(39, 48)
    ax.set_xlabel("Longitude (°)")
    ax.set_ylabel("Latitude (°)")
    ax.set_title("Northeast near-term precipitation pattern from NOAA forecasts")
    ax.grid(True, alpha=0.25)
    _draw_state_outlines(ax)
    colors = {"Snow / wintry": "#3d78c5", "Rain": "#2d9b73", "No precipitation signal": "#87929c"}
    for city, kind in precipitation_cities:
        ax.scatter(city["longitude"], city["latitude"], color=colors[kind], edgecolor="white", linewidth=0.7, s=42, zorder=4)
    for kind, color in colors.items():
        ax.scatter([], [], color=color, s=55, label=kind)
    ax.legend(loc="lower left")
    path = output_dir / "precipitation-pattern"
    fig.savefig(path.with_suffix(".svg"), metadata={"Source": "NOAA National Weather Service"})
    fig.savefig(path.with_suffix(".png"), dpi=180, metadata={"Software": "Matplotlib", "Source": "NOAA National Weather Service"})
    plt.close(fig)
    charts.extend([path.with_suffix(".svg").name, path.with_suffix(".png").name])

    waves = report.get("coastal_waves", [])
    if waves:
        fig, ax = plt.subplots(figsize=(11, 8), constrained_layout=True)
        ax.set_xlim(-80, -65)
        ax.set_ylim(37, 46)
        ax.set_xlabel("Longitude (°)")
        ax.set_ylabel("Latitude (°)")
        ax.set_title("Northeast coastal significant wave height from NOAA buoys")
        ax.grid(True, alpha=0.25)
        _draw_state_outlines(ax)
        sizes = [max(90, wave["wave_height_ft"] * 150) for wave in waves]
        scatter = ax.scatter(
            [wave["longitude"] for wave in waves],
            [wave["latitude"] for wave in waves],
            c=[wave["wave_height_ft"] for wave in waves],
            s=sizes,
            cmap="Blues",
            edgecolor="white",
            linewidth=1,
            zorder=4,
        )
        for wave in waves:
            ax.annotate(f'{wave["name"]}\n{wave["wave_height_ft"]:.1f} ft', (wave["longitude"], wave["latitude"]), xytext=(6, 6), textcoords="offset points", fontsize=8)
        colorbar = fig.colorbar(scatter, ax=ax, pad=0.02)
        colorbar.set_label("Significant wave height (ft)")
        path = output_dir / "coastal-wave-heights"
        fig.savefig(path.with_suffix(".svg"), metadata={"Source": "NOAA National Data Buoy Center"})
        fig.savefig(path.with_suffix(".png"), dpi=180, metadata={"Software": "Matplotlib", "Source": "NOAA National Data Buoy Center"})
        plt.close(fig)
        charts.extend([path.with_suffix(".svg").name, path.with_suffix(".png").name])
    return charts
