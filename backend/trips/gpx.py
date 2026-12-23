"""Экспорт маршрута в GPX 1.1 — для Organic Maps, OsmAnd, Garmin и т.п."""

import xml.etree.ElementTree as ET

from django.http import HttpResponse

NAMESPACE = "http://www.topografix.com/GPX/1/1"


def build_gpx(name, points, track=None):
    """points — [{lat, lng, name, desc?, ele?}] по порядку; track — [[lng, lat], ...]."""
    root = ET.Element("gpx", {"version": "1.1", "creator": "travel planner", "xmlns": NAMESPACE})
    ET.SubElement(ET.SubElement(root, "metadata"), "name").text = name

    def add_point(parent, tag, point):
        node = ET.SubElement(parent, tag, {"lat": f"{point['lat']:.6f}", "lon": f"{point['lng']:.6f}"})
        # Порядок дочерних элементов задан схемой GPX: ele, name, desc.
        if point.get("ele") is not None:
            ET.SubElement(node, "ele").text = str(point["ele"])
        ET.SubElement(node, "name").text = point["name"]
        if point.get("desc"):
            ET.SubElement(node, "desc").text = point["desc"]

    for point in points:
        add_point(root, "wpt", point)
    route = ET.SubElement(root, "rte")
    ET.SubElement(route, "name").text = name
    for point in points:
        add_point(route, "rtept", point)
    if track:
        node = ET.SubElement(root, "trk")
        ET.SubElement(node, "name").text = name
        segment = ET.SubElement(node, "trkseg")
        for lng, lat in track:
            ET.SubElement(segment, "trkpt", {"lat": f"{lat:.6f}", "lon": f"{lng:.6f}"})
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def gpx_response(content, filename):
    response = HttpResponse(content, content_type="application/gpx+xml")
    response["Content-Disposition"] = f'attachment; filename="{filename}.gpx"'
    return response


def road_track(points):
    """Линия по дорогам через точки или None, если сервис маршрутов недоступен."""
    from kuhiston.routing import route_path

    if len(points) < 2:
        return None
    path = route_path([(p["lat"], p["lng"]) for p in points])
    if path["source"] != "osrm":
        return None
    return [coordinate for leg in path["legs"] for coordinate in leg["coordinates"]]
