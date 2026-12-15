---
title: Maps & geography
blurb: Draw your own countries, lakes, rivers and cities on a map with GeoJSON.
---

# Maps & geography

Put a `<geojson>` tag on a card and its shapes are drawn on a map. CalmCards doesn't ship any geography of its own. You bring the shapes, so a card can show a country, a lake, a river, a hiking route or a handful of cities.

The background map has **no place names**, so "Which lake is this?" doesn't print its own answer.

## A city

```html card
Which city is this?

<geojson>
{"type": "Point", "coordinates": [4.9041, 52.3676]}
</geojson>
```

Coordinates are **[longitude, latitude]**, in that order (GeoJSON's convention, the reverse of what most map apps show).

## A lake, with styling

A rough hand-drawn outline of Lake Geneva. A lake on its own is just a blob, so `zoom="7"` pulls back far enough that the Alps, the Jura and the French–Swiss border give it away:

```html card
<geojson height="260" zoom="7">
{"type": "Feature",
 "properties": {"fill": "#2563eb", "stroke": "#1e40af"},
 "geometry": {"type": "Polygon", "coordinates": [[
   [6.15, 46.18], [6.17, 46.25], [6.24, 46.34], [6.34, 46.42], [6.50, 46.47],
   [6.63, 46.48], [6.84, 46.43], [6.92, 46.38], [6.86, 46.35], [6.59, 46.37],
   [6.48, 46.35], [6.33, 46.34], [6.24, 46.27], [6.15, 46.18]
 ]]}}
</geojson>
```

## Several places, with labels

A `FeatureCollection` holds any mix of points, lines and areas. A `label` property writes text on the map, so put labels on the back of the card, not the front.

```html card
<geojson>
{"type": "FeatureCollection", "features": [
  {"type": "Feature", "properties": {"label": "Lisbon"},
   "geometry": {"type": "Point", "coordinates": [-9.139, 38.722]}},
  {"type": "Feature", "properties": {"label": "Porto", "marker-color": "#2563eb"},
   "geometry": {"type": "Point", "coordinates": [-8.611, 41.150]}},
  {"type": "Feature", "properties": {"stroke": "#16a34a", "stroke-width": 3},
   "geometry": {"type": "LineString", "coordinates": [[-9.139, 38.722], [-8.611, 41.150]]}}
]}
</geojson>
```

## Tag attributes

- `bbox="west,south,east,north"` sets the area to show, in degrees. Use it to zoom out around a city, e.g. `bbox="-10,35,4,44"` for all of Iberia. Without it, the map fits your shapes.
- `zoom` sets how much of the world to show around your shapes: `0` is the whole world, about `5` a country, `7` a region, `10` a city, `14` a neighbourhood. Without it, the map zooms to fit your shapes snugly. Combine it with `bbox` to centre on a different spot.
- `height` is the map height in pixels. Without it, the map grows to fill the space the card leaves (in both flashcard and multiple-choice practice), or is 320 pixels tall elsewhere. Leave it out unless you want a fixed size.

## Feature properties

These follow the [simplestyle](https://github.com/mapbox/simplestyle-spec) conventions, so files from [geojson.io](https://geojson.io) work as-is:

- `fill`, `fill-opacity` set the colour and opacity of areas.
- `stroke`, `stroke-width`, `stroke-opacity` style outlines and lines.
- `marker-color`, `marker-size` (`small`, `medium`, `large`) style points.
- `label` is text drawn on the map. Other properties such as `name` are ignored, so they never give the answer away.

## Where to get shapes

- [geojson.io](https://geojson.io) lets you draw a shape on a map and copy the GeoJSON.
- [Natural Earth](https://www.naturalearthdata.com/) has free country, lake and river outlines.
- Real outlines can be large. Run them through [mapshaper](https://mapshaper.org) ("Simplify") first so the card stays quick to edit and sync.

## Notes

- The background map comes from [OpenFreeMap](https://openfreemap.org) (© OpenMapTiles, © OpenStreetMap contributors). It's free and needs no API key, but reviewing a map card needs an internet connection.
- Drag or use the +/− buttons to explore. The scroll wheel is left alone so it keeps scrolling the page.
- The terminal reviewer and the handheld client can't draw maps and show `[map]` instead.
