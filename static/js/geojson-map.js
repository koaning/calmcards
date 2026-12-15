// Turn the server's <div class="geojson-map" data-geojson="…"> placeholders
// (from a card's <geojson> tag, see src/content/geojson.py) into maps.
//
// The base map is OpenFreeMap's vector tiles (free, no API key) drawn with
// MapLibre GL. We strip every text/icon layer from the style, so a geography
// card shows coastlines, borders, rivers and lakes without printing the answer.
// Shapes follow a subset of the simplestyle spec (fill, stroke, marker-color, …)
// and a `label` property draws text; `name` is never shown.
(function () {
  'use strict';

  var STYLE_URL = {
    light: 'https://tiles.openfreemap.org/styles/positron',
    dark: 'https://tiles.openfreemap.org/styles/dark',
  };
  var SCRIPT_URL = (document.currentScript && document.currentScript.src) || '';
  var ACCENT = '#e11d48';
  var SOURCE = 'card-geojson';
  var maps = [];
  var styleCache = {};
  var maplibrePromise = null;

  // Resolve vendored MapLibre URLs relative to this script's own URL so both
  // Flask (`/static/js/geojson-map.js`) and static `site/` (including GitHub
  // Pages subpaths and nested `/docs/<slug>/` pages) work without rewriting.
  function vendorAssetUrl(relPath) {
    if (SCRIPT_URL) {
      try {
        return new URL(relPath, SCRIPT_URL).href;
      } catch (e) { /* fall through */ }
    }
    return '/static/' + relPath.replace(/^\.\.\//, '');
  }

  function ensureMapLibre() {
    if (typeof window.maplibregl !== 'undefined') {
      return Promise.resolve(window.maplibregl);
    }
    if (!maplibrePromise) {
      maplibrePromise = new Promise(function (resolve, reject) {
        if (!document.querySelector('link[data-maplibre-css]')) {
          var link = document.createElement('link');
          link.rel = 'stylesheet';
          link.href = vendorAssetUrl('../vendor/maplibre/maplibre-gl.css');
          link.setAttribute('data-maplibre-css', 'true');
          document.head.appendChild(link);
        }
        var existing = document.querySelector('script[data-maplibre-js]');
        if (existing) {
          existing.addEventListener('load', function () { resolve(window.maplibregl); });
          existing.addEventListener('error', function () { reject(new Error('Failed to load MapLibre GL')); });
          return;
        }
        var script = document.createElement('script');
        script.src = vendorAssetUrl('../vendor/maplibre/maplibre-gl.js');
        script.async = true;
        script.setAttribute('data-maplibre-js', 'true');
        script.onload = function () {
          if (typeof window.maplibregl !== 'undefined') resolve(window.maplibregl);
          else reject(new Error('MapLibre GL did not register global'));
        };
        script.onerror = function () {
          maplibrePromise = null;
          reject(new Error('Failed to load MapLibre GL'));
        };
        document.head.appendChild(script);
      });
    }
    return maplibrePromise;
  }

  function theme() {
    return document.documentElement.classList.contains('dark') ? 'dark' : 'light';
  }

  // Fetch a base style once per theme, minus its labels and icons. We keep the
  // style's glyphs, which our own `label` layer uses.
  function baseStyle(name) {
    if (!styleCache[name]) {
      styleCache[name] = fetch(STYLE_URL[name])
        .then(function (r) {
          if (!r.ok) throw new Error('map style ' + r.status);
          return r.json();
        })
        .then(function (style) {
          style.layers = style.layers.filter(function (layer) { return layer.type !== 'symbol'; });
          return style;
        });
      styleCache[name].catch(function () { delete styleCache[name]; });
    }
    return styleCache[name];
  }

  // simplestyle property → paint expression with a safe fallback (invalid
  // colours and numbers fall through to the default instead of erroring).
  function color(props, fallback) {
    var options = props.map(function (p) { return ['get', p]; });
    return ['to-color'].concat(options, [fallback]);
  }
  function num(prop, fallback) {
    // `to-number` turns a missing property (null) into 0, not the fallback.
    return ['case', ['has', prop], ['to-number', ['get', prop], fallback], fallback];
  }

  var POLYGON = ['match', ['geometry-type'], ['Polygon', 'MultiPolygon'], true, false];
  var LINE = ['match', ['geometry-type'], ['LineString', 'MultiLineString'], true, false];
  var POINT = ['match', ['geometry-type'], ['Point', 'MultiPoint'], true, false];

  function overlayLayers(dark) {
    var halo = dark ? '#171717' : '#ffffff';
    var ink = dark ? '#f5f5f5' : '#171717';
    return [
      {
        id: 'card-fill', type: 'fill', source: SOURCE, filter: POLYGON,
        paint: {
          'fill-color': color(['fill', 'stroke'], ACCENT),
          'fill-opacity': num('fill-opacity', 0.35),
        },
      },
      {
        id: 'card-line', type: 'line', source: SOURCE, filter: ['any', POLYGON, LINE],
        layout: { 'line-join': 'round', 'line-cap': 'round' },
        paint: {
          'line-color': color(['stroke', 'fill'], ACCENT),
          'line-width': num('stroke-width', 2),
          'line-opacity': num('stroke-opacity', 1),
        },
      },
      {
        id: 'card-point', type: 'circle', source: SOURCE, filter: POINT,
        paint: {
          'circle-color': color(['marker-color', 'fill'], ACCENT),
          'circle-radius': ['match', ['get', 'marker-size'], 'small', 5, 'large', 10, 7],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 2,
        },
      },
      {
        id: 'card-label', type: 'symbol', source: SOURCE, filter: ['has', 'label'],
        layout: {
          'text-field': ['to-string', ['get', 'label']],
          'text-font': ['Noto Sans Bold'],
          'text-size': 13,
          'text-offset': ['case', POINT, ['literal', [0, -1.3]], ['literal', [0, 0]]],
          'text-anchor': ['case', POINT, 'bottom', 'center'],
          'text-allow-overlap': true,
        },
        paint: { 'text-color': ink, 'text-halo-color': halo, 'text-halo-width': 1.5 },
      },
    ];
  }

  // Bounding box of every position in a GeoJSON object: [w, s, e, n].
  function extent(data) {
    var box = [Infinity, Infinity, -Infinity, -Infinity];
    (function walk(value) {
      if (!value || typeof value !== 'object') return;
      if (typeof value[0] === 'number' && typeof value[1] === 'number') {
        box[0] = Math.min(box[0], value[0]); box[1] = Math.min(box[1], value[1]);
        box[2] = Math.max(box[2], value[0]); box[3] = Math.max(box[3], value[1]);
        return;
      }
      if (Array.isArray(value)) { value.forEach(walk); return; }
      walk(value.coordinates); walk(value.geometry);
      walk(value.features); walk(value.geometries);
    })(data);
    return isFinite(box[0]) ? box : null;
  }

  function parseBbox(value) {
    if (!value) return null;
    var v = value.split(',').map(Number);
    return v.length === 4 && v.every(isFinite) ? v : null;
  }

  function fit(entry) {
    var b = entry.bounds;
    if (!b) return;
    if (entry.zoom !== null) {
      // An explicit zoom: centre on the shapes (or bbox) and show that much
      // of the world, e.g. zoom out so a lake's surroundings give it away.
      entry.map.jumpTo({ center: [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], zoom: entry.zoom });
    } else if (b[2] - b[0] < 1e-6 && b[3] - b[1] < 1e-6) {
      // A single point: show its surroundings rather than zooming to the max.
      entry.map.jumpTo({ center: [b[0], b[1]], zoom: 8 });
    } else {
      // Extra room at the top for labels drawn above points.
      entry.map.fitBounds([[b[0], b[1]], [b[2], b[3]]], {
        padding: { top: 40, bottom: 40, left: 32, right: 32 }, maxZoom: 12, animate: false,
      });
    }
  }

  function showError(el, message) {
    el.removeAttribute('style');
    el.className = 'geojson-error';
    el.textContent = 'Map could not be drawn: ' + message;
  }

  function addOverlay(entry) {
    var map = entry.map;
    if (!map.getSource(SOURCE)) map.addSource(SOURCE, { type: 'geojson', data: entry.data });
    overlayLayers(entry.theme === 'dark').forEach(function (layer) {
      if (!map.getLayer(layer.id)) map.addLayer(layer);
    });
  }

  function initMap(el) {
    var data;
    try {
      data = JSON.parse(el.getAttribute('data-geojson'));
    } catch (e) {
      showError(el, 'invalid GeoJSON.');
      return;
    }
    el.setAttribute('data-geojson-ready', 'true');
    // Cards flip on click. Clicks inside the map (the +/- buttons, a
    // double-click zoom, the end of a drag) are for the map, so keep them
    // from bubbling up to the card.
    ['click', 'dblclick'].forEach(function (type) {
      el.addEventListener(type, function (event) { event.stopPropagation(); });
    });
    var name = theme();

    Promise.all([ensureMapLibre(), baseStyle(name)]).then(function (results) {
      var maplibregl = results[0];
      var style = results[1];
      if (!el.isConnected) return;
      var map = new maplibregl.Map({
        container: el,
        style: style,
        // A card is mostly scrolled and keyed through: don't hijack the wheel
        // or the review shortcuts. Drag, pinch and the +/- buttons still work.
        scrollZoom: false,
        keyboard: false,
        dragRotate: false,
        pitchWithRotate: false,
        attributionControl: { compact: true },
        renderWorldCopies: true,
      });
      map.touchZoomRotate.disableRotation();
      map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-left');

      var entry = {
        el: el,
        map: map,
        data: data,
        theme: name,
        bounds: parseBbox(el.getAttribute('data-bbox')) || extent(data),
        zoom: el.hasAttribute('data-zoom') ? Number(el.getAttribute('data-zoom')) : null,
        fitted: false,
        userMoved: false,
      };
      maps.push(entry);
      el.geojsonMap = map;  // handy for debugging and tests
      // Re-add our shapes whenever the base style is (re)loaded (theme swap).
      map.on('style.load', function () { addOverlay(entry); });
      if (map.style && map.style._loaded) addOverlay(entry);

      // Start the compact attribution collapsed to its (i) button; MapLibre
      // opens it once the sources' attribution arrives, which covers much of
      // a small map. The (i) button still opens it.
      var collapseAttribution = function () {
        var attrib = el.querySelector('.maplibregl-ctrl-attrib.maplibregl-compact-show');
        if (attrib) attrib.classList.remove('maplibregl-compact-show');
      };
      map.once('load', collapseAttribution);
      map.once('idle', collapseAttribution);

      // Once the learner drags or zooms, stop reframing on resize.
      map.on('movestart', function (e) {
        if (e.originalEvent) entry.userMoved = true;
      });

      // Cards are often rendered while hidden (the answer side, a flipping
      // deck), and a map without a fixed height grows and shrinks with the
      // room its card leaves (flipping, multiple-choice buttons, window
      // resizes). The map measures its container, so resize and refit
      // whenever that size changes.
      var lastSize = '';
      var refresh = function () {
        if (!el.isConnected || el.clientWidth === 0 || el.clientHeight === 0) return;
        var size = el.clientWidth + 'x' + el.clientHeight;
        if (size === lastSize && entry.fitted) return;
        lastSize = size;
        map.resize();
        if (!entry.fitted || !entry.userMoved) {
          entry.fitted = true;
          fit(entry);
        }
      };
      if (window.ResizeObserver) new ResizeObserver(refresh).observe(el);
      refresh();
      if (!entry.fitted) fit(entry);
    }).catch(function (error) {
      console.error('geojson map:', error);
      el.removeAttribute('data-geojson-ready');
      showError(el, 'the base map could not be loaded.');
    });
  }

  window.renderGeojsonMaps = function (root) {
    // Free maps (and their WebGL contexts) whose card was re-rendered away.
    maps = maps.filter(function (entry) {
      if (entry.el.isConnected) return true;
      entry.map.remove();
      return false;
    });
    var targets = (root || document).querySelectorAll('.geojson-map:not([data-geojson-ready])');
    if (targets.length === 0) return;
    targets.forEach(initMap);
  };

  // Swap light/dark base maps with the site theme.
  new MutationObserver(function () {
    var name = theme();
    maps.forEach(function (entry) {
      if (entry.theme === name) return;
      entry.theme = name;
      baseStyle(name).then(function (style) {
        if (entry.theme === name) entry.map.setStyle(style, { diff: false });
      });
    });
  }).observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });

  // Server-rendered pages (the docs) have maps in the initial HTML.
  document.addEventListener('DOMContentLoaded', function () {
    window.renderGeojsonMaps(document);
  });
})();
