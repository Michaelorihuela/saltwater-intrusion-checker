import streamlit as st
import geopandas as gpd
from shapely.geometry import Point
from shapely.ops import split
from geopy.geocoders import Nominatim
from geopy.extra.rate_limiter import RateLimiter
import folium
from streamlit_folium import st_folium

st.set_page_config(page_title="Intrusion Line Checker", layout="wide")

@st.cache_data
def load_intrusion_line(path: str) -> gpd.GeoDataFrame:
    gdf = gpd.read_file(path)
    if gdf.crs is None:
        gdf = gdf.set_crs("EPSG:4326")
    else:
        gdf = gdf.to_crs("EPSG:4326")
    return gdf

@st.cache_data
def load_miami_dade_boundary() -> gpd.GeoDataFrame:
    # Miami-Dade: Florida STATEFP=12, COUNTYFP=086
    url = "https://www2.census.gov/geo/tiger/TIGER2023/COUNTY/tl_2023_us_county.zip"
    counties = gpd.read_file(url).to_crs("EPSG:4326")
    md = counties[(counties["STATEFP"] == "12") & (counties["COUNTYFP"] == "086")].copy()
    if md.empty:
        raise RuntimeError("Could not load Miami-Dade boundary from TIGER file.")
    return md

def geocode_address(address: str):
    geolocator = Nominatim(user_agent="intrusion-line-checker")
    geocode = RateLimiter(geolocator.geocode, min_delay_seconds=1)
    loc = geocode(address)
    if not loc:
        return None
    return loc.latitude, loc.longitude

def classify_east_west(miami_dade_poly, intrusion_line_geom, pt_wgs84: Point) -> str:
    # Use a projected CRS for robust splitting/containment
    county_3857 = gpd.GeoSeries([miami_dade_poly], crs="EPSG:4326").to_crs("EPSG:3857").iloc[0]
    line_3857   = gpd.GeoSeries([intrusion_line_geom], crs="EPSG:4326").to_crs("EPSG:3857").iloc[0]
    pt_3857     = gpd.GeoSeries([pt_wgs84], crs="EPSG:4326").to_crs("EPSG:3857").iloc[0]

    pieces = split(county_3857, line_3857)
    if len(pieces.geoms) < 2:
        return "Could not split Miami-Dade polygon with the line (line may not fully cut across)."

    # Decide which piece is "east" by centroid longitude (back in EPSG:4326)
    pieces_gdf = gpd.GeoDataFrame(geometry=list(pieces.geoms), crs="EPSG:3857").to_crs("EPSG:4326")
    pieces_gdf["centroid_lon"] = pieces_gdf.geometry.centroid.x

    east_poly = pieces_gdf.sort_values("centroid_lon", ascending=False).iloc[0].geometry
    west_poly = pieces_gdf.sort_values("centroid_lon", ascending=True).iloc[0].geometry

    east_3857 = gpd.GeoSeries([east_poly], crs="EPSG:4326").to_crs("EPSG:3857").iloc[0]
    west_3857 = gpd.GeoSeries([west_poly], crs="EPSG:4326").to_crs("EPSG:3857").iloc[0]

    if pt_3857.within(east_3857):
        return "EAST of intrusion line"
    if pt_3857.within(west_3857):
        return "WEST of intrusion line"
    return "Point is outside Miami-Dade (or exactly on the boundary/line)."

# ---------- UI ----------
st.title("Miami-Dade Saltwater Intrusion Line Checker")

geojson_path = st.text_input("Intrusion line file", "intrusion_line.geojson")
address = st.text_input("Address (include city/state)", "")

# Load data
intrusion_gdf = load_intrusion_line(geojson_path)
intrusion_line = intrusion_gdf.unary_union
md = load_miami_dade_boundary()
md_poly = md.geometry.iloc[0]

# Base map centered roughly on Miami
m = folium.Map(location=[25.70, -80.30], zoom_start=10, control_scale=True)

# Add intrusion line (always visible)
folium.GeoJson(
    intrusion_gdf.to_json(),
    name="Intrusion Line",
    style_function=lambda _: {"weight": 4, "opacity": 0.9},
).add_to(m)

# Add Miami-Dade outline (optional but helpful)
folium.GeoJson(
    md.to_json(),
    name="Miami-Dade",
    style_function=lambda _: {"weight": 2, "fillOpacity": 0.0},
).add_to(m)

result = None
pt = None

if address.strip():
    coords = geocode_address(address)
    if coords:
        lat, lon = coords
        pt = Point(lon, lat)
        result = classify_east_west(md_poly, intrusion_line, pt)

        folium.Marker(
            [lat, lon],
            popup=f"{address}<br><b>{result}</b>",
            tooltip=result,
        ).add_to(m)

        m.location = [lat, lon]
        m.zoom_start = 13
    else:
        st.error("Could not geocode that address. Try adding city + ZIP.")

folium.LayerControl().add_to(m)

col1, col2 = st.columns([2, 1], gap="large")
with col1:
    st_folium(m, width=900, height=650)

with col2:
    st.subheader("Result")
    if result:
        st.success(result)
        st.write(address)
    else:
        st.info("Type an address to drop a pin and classify East/West.")
    

