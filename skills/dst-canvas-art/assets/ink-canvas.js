/* Browser Canvas 2D. All public coordinates and widths are in drawing units. */
(() => {
  "use strict";

  function raster(width, height, density) {
    if (![width, height, density].every(value => Number.isFinite(value) && value > 0)) {
      throw new RangeError("Canvas dimensions and density must be positive finite numbers.");
    }
    const canvas = document.createElement("canvas");
    canvas.width = Math.ceil(width * density);
    canvas.height = Math.ceil(height * density);
    return canvas;
  }

  function seeded(seed) {
    let state = 2166136261;
    for (const ch of String(seed)) {
      state = Math.imul(state ^ ch.codePointAt(0), 16777619);
    }
    return () => {
      state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
      return state / 4294967296;
    };
  }

  // Four control points and four full brush widths. Zero-width ends make a pointed nib.
  function taper(ctx, points, widths, color) {
    if (points.length !== 4 || !points.every(p => p.length === 2 && p.every(Number.isFinite)) ||
        widths.length !== 4 || !widths.every(w => Number.isFinite(w) && w >= 0)) {
      throw new TypeError("taper expects four [x, y] points and four nonnegative widths.");
    }
    const [a, b, c, d] = points;
    const vectors = [a, b, c].map((p, i) => [points[i + 1][0] - p[0], points[i + 1][1] - p[1]]);
    const length = vectors.reduce((sum, [x, y]) => sum + Math.hypot(x, y), 0);
    if (!length) return;

    const steps = Math.max(12, Math.min(256, Math.ceil(length / 2)));
    const left = [];
    const right = [];
    let tangent = vectors.find(([x, y]) => x || y);
    let startAngle;
    let endAngle;
    for (let i = 0; i <= steps; i++) {
      const t = i / steps;
      const u = 1 - t;
      const basis = [u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t];
      const x = basis[0] * a[0] + basis[1] * b[0] + basis[2] * c[0] + basis[3] * d[0];
      const y = basis[0] * a[1] + basis[1] * b[1] + basis[2] * c[1] + basis[3] * d[1];
      const dx = u * u * vectors[0][0] + 2 * u * t * vectors[1][0] + t * t * vectors[2][0];
      const dy = u * u * vectors[0][1] + 2 * u * t * vectors[1][1] + t * t * vectors[2][1];
      if (dx || dy) tangent = [dx, dy];
      const normalAngle = Math.atan2(tangent[1], tangent[0]) + Math.PI / 2;
      const k = Math.min(2, Math.floor(t * 3));
      const f = t * 3 - k;
      const eased = f * f * (3 - 2 * f);
      const radius = (widths[k] + (widths[k + 1] - widths[k]) * eased) / 2;
      const nx = Math.cos(normalAngle) * radius;
      const ny = Math.sin(normalAngle) * radius;
      left.push([x + nx, y + ny]);
      right.push([x - nx, y - ny]);
      if (i === 0) startAngle = normalAngle;
      endAngle = normalAngle;
    }

    const path = new Path2D();
    path.moveTo(...left[0]);
    for (const p of left.slice(1)) path.lineTo(...p);
    if (widths[3]) path.arc(...d, widths[3] / 2, endAngle, endAngle - Math.PI, true);
    for (let i = steps; i >= 0; i--) path.lineTo(...right[i]);
    if (widths[0]) path.arc(...a, widths[0] / 2, startAngle - Math.PI, startAngle - 2 * Math.PI, true);
    path.closePath();
    ctx.save();
    ctx.fillStyle = color;
    ctx.fill(path);
    ctx.restore();
  }

  // The returned canvas keeps the same anchor even when the painted silhouette changes.
  function frame(width, height, [anchorX, anchorY], density, paint) {
    const canvas = raster(width, height, density);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(density, 0, 0, density, anchorX * density, anchorY * density);
    paint(ctx);
    return canvas;
  }

  function alphaBounds(canvas) {
    const {width, height} = canvas;
    const pixels = canvas.getContext("2d").getImageData(0, 0, width, height).data;
    let left = width, top = height, right = -1, bottom = -1;
    for (let y = 0; y < height; y++) {
      for (let x = 0, alpha = (y * width) * 4 + 3; x < width; x++, alpha += 4) {
        if (!pixels[alpha]) continue;
        left = Math.min(left, x);
        right = Math.max(right, x);
        top = Math.min(top, y);
        bottom = Math.max(bottom, y);
      }
    }
    return right < 0 ? null : {left, top, right, bottom};
  }

  // Bounds enclose the whole stroke with room on each side. Empty parts are valid.
  function symbol([originX, originY, width, height], density, paint) {
    const source = frame(width, height, [-originX, -originY], density, paint);
    const bounds = alphaBounds(source);
    if (!bounds) return {canvas: null, x: 0, y: 0, width: 0, height: 0};
    const {left, top, right, bottom} = bounds;
    if (left === 0 || top === 0 || right === source.width - 1 || bottom === source.height - 1) {
      throw new RangeError("The symbol touches its working boundary. Expand its drawing bounds.");
    }
    const x = left - 1;
    const y = top - 1;
    const cut = raster(right - left + 3, bottom - top + 3, 1);
    cut.getContext("2d").drawImage(source, x, y, cut.width, cut.height, 0, 0, cut.width, cut.height);
    return {
      canvas: cut,
      x: originX + x / density,
      y: originY + y / density,
      width: cut.width / density,
      height: cut.height / density
    };
  }

  function stamp(ctx, part, x = 0, y = 0) {
    if (part.canvas) ctx.drawImage(part.canvas, x + part.x, y + part.y, part.width, part.height);
  }

  globalThis.DstInk = Object.freeze({seeded, taper, frame, symbol, stamp});
})();
