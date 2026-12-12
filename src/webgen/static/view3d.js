/* The part zoom's 3D view: a part's LDraw model (assets/3d/<name>.ldm, made by webgen/ldraw.py)
   drawn with WebGL2, one movable light with shadows, turned and zoomed by hand.
   window.View3D: ok (WebGL2 available), el() (the viewer: canvas and controls, made once and
   moved into each zoom), load(url, colourHex, trans) -> Promise of size in mm or null, stop(). */
(function () {
  "use strict";
  const probe = document.createElement("canvas").getContext("webgl2");
  if (!probe) { window.View3D = { ok: false }; return; }
  probe.getExtension("WEBGL_lose_context")?.loseContext();

  const prefs = {
    get(k, d) { try { const v = JSON.parse(localStorage.getItem(`lego:v3:${k}`)); return v ?? d; } catch { return d; } },
    set(k, v) { try { localStorage.setItem(`lego:v3:${k}`, JSON.stringify(v)); } catch { /* private mode */ } },
  };

  // ------------------------------------------------------------ small matrix kit (column-major 4×4)
  const mul = (a, b) => {
    const o = new Float32Array(16);
    for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
      let s = 0;
      for (let k = 0; k < 4; k++) s += a[k * 4 + r] * b[c * 4 + k];
      o[c * 4 + r] = s;
    }
    return o;
  };
  const perspective = (fov, asp, n, f) => {
    const t = 1 / Math.tan(fov / 2), o = new Float32Array(16);
    o[0] = t / asp; o[5] = t; o[10] = (f + n) / (n - f); o[11] = -1; o[14] = 2 * f * n / (n - f);
    return o;
  };
  const ortho = (r, n, f) => {
    const o = new Float32Array(16);
    o[0] = 1 / r; o[5] = 1 / r; o[10] = -2 / (f - n); o[14] = -(f + n) / (f - n); o[15] = 1;
    return o;
  };
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const norm = (a) => { const l = Math.hypot(...a) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  function lookAt(eye, at, up) {
    const z = norm(sub(eye, at)), x = norm(cross(up, z)), y = cross(z, x);
    return new Float32Array([x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0,
      -dot(x, eye), -dot(y, eye), -dot(z, eye), 1]);
  }
  // rotations as 3×3 row-major arrays; the part's turn is kept as one of these
  const rot = (axis, a) => {
    const c = Math.cos(a), s = Math.sin(a);
    return axis === "x" ? [1, 0, 0, 0, c, -s, 0, s, c] : [c, 0, s, 0, 1, 0, -s, 0, c];
  };
  const mul3 = (a, b) => {
    const o = [];
    for (let r = 0; r < 3; r++) for (let c = 0; c < 3; c++) o.push(a[r * 3] * b[c] + a[r * 3 + 1] * b[3 + c] + a[r * 3 + 2] * b[6 + c]);
    return o;
  };

  const to4 = (m) => new Float32Array([m[0], m[3], m[6], 0, m[1], m[4], m[7], 0, m[2], m[5], m[8], 0, 0, 0, 0, 1]);
  const VIEWS = {   // [tilt about x, turn about y]; LDraw's front faces the camera at [0, 0]
    home: [0.42, 2 * Math.PI - 0.65], front: [0, 0], back: [0, Math.PI], left: [0, Math.PI / 2], right: [0, -Math.PI / 2],
    top: [Math.PI / 2, 0], bottom: [-Math.PI / 2, 0],
  };
  const TAU = Math.PI * 2, HALF = Math.PI / 2;
  const wrap = (a) => ((a % TAU) + TAU) % TAU;
  const clampTilt = (a) => Math.max(-HALF, Math.min(HALF, a));

  // ------------------------------------------------------------ shaders
  const VS = `#version 300 es
    in vec3 aPos; in vec3 aNor; in vec4 aCol;
    uniform mat4 uR, uVP, uLVP;
    out vec3 vPos, vNor; out vec4 vCol, vSh;
    void main() {
      vec4 w = uR * vec4(aPos, 1.0);
      vPos = w.xyz; vNor = mat3(uR) * aNor; vCol = aCol; vSh = uLVP * w;
      gl_Position = uVP * w;
    }`;
  const FS = `#version 300 es
    precision highp float; precision highp sampler2DShadow;
    in vec3 vPos, vNor; in vec4 vCol, vSh;
    uniform vec3 uL, uCam, uMain; uniform float uAlpha, uSun, uFill, uShadows;
    uniform sampler2DShadow uSM;
    out vec4 o;
    void main() {
      vec3 n = normalize(vNor); if (!gl_FrontFacing) n = -n;
      vec3 base = pow(vCol.a == 0.0 ? uMain : vCol.rgb, vec3(2.2));
      vec3 v = normalize(uCam - vPos);
      float d = max(dot(n, uL), 0.0), sh = 1.0;
      if (uShadows > 0.5 && d > 0.0) {
        vec3 p = vSh.xyz / vSh.w * 0.5 + 0.5;
        vec2 ts = 1.0 / vec2(textureSize(uSM, 0));
        sh = 0.0;
        for (int x = -1; x <= 1; x++) for (int y = -1; y <= 1; y++)
          sh += texture(uSM, vec3(p.xy + vec2(x, y) * ts, p.z - 0.0004));
        sh /= 9.0;
      }
      // glossy plastic: a tight highlight plus a broad sheen, and the "room" reflected more at grazing angles
      float ndh = max(dot(n, normalize(uL + v)), 0.0);
      float spec = (pow(ndh, 90.0) * 0.6 + pow(ndh, 14.0) * 0.1) * step(0.001, d);
      float fres = 0.04 + 0.96 * pow(1.0 - max(dot(n, v), 0.0), 5.0);
      float sky = mix(0.15, 1.0, smoothstep(-0.4, 0.9, reflect(-v, n).y));
      float amb = uFill * (0.7 + 0.3 * n.y);            // a bit more fill from above
      vec3 c = base * (amb + d * sh * uSun) + vec3(spec * sh * uSun) + vec3(sky * uFill * (0.08 + 0.5 * fres));
      o = vec4(pow(c, vec3(1.0 / 2.2)), uAlpha);
    }`;
  const VS_DEPTH = `#version 300 es
    in vec3 aPos; uniform mat4 uM;
    void main() { gl_Position = uM * vec4(aPos, 1.0); }`;
  const FS_DEPTH = `#version 300 es
    precision mediump float; out vec4 o; void main() { o = vec4(1.0); }`;
  const FS_LINE = `#version 300 es
    precision mediump float; uniform vec3 uC; out vec4 o; void main() { o = vec4(uC, 1.0); }`;

  // ------------------------------------------------------------ the mesh file -> drawable arrays
  const files = new Map();   // url -> Promise<ArrayBuffer>
  function fetchMesh(url) {
    if (!files.has(url)) files.set(url, fetch(url).then((r) => { if (!r.ok) throw new Error(r.status); return r.arrayBuffer(); }));
    return files.get(url).catch((e) => { files.delete(url); throw e; });
  }
  const CREASE = Math.cos(38 * Math.PI / 180);   // faces meeting at a sharper angle keep a hard edge
  function decode(buf) {
    const dv = new DataView(buf);
    if (dv.getUint32(0, true) !== 0x314d444c) throw new Error("not a mesh");   // "LDM1"
    const nv = dv.getUint32(4, true), nt = dv.getUint32(8, true), ne = dv.getUint32(12, true);
    const np = dv.getUint16(16, true), big = dv.getUint16(18, true) & 1, scale = dv.getFloat32(32, true);
    let off = 36;
    const al = (n) => { const o = off; off += n + (-n & 3); return o; };
    const pal = new Uint8Array(buf, al(np * 4), np * 4);
    const qp = new Int16Array(buf, al(nv * 6), nv * 3);
    const idx = big ? new Uint32Array(buf, al(nt * 12), nt * 3) : new Uint16Array(buf, al(nt * 6), nt * 3);
    const tc = new Uint8Array(buf, al(nt), nt);
    const qe = new Int16Array(buf, al(ne * 12), ne * 6);
    // positions fitted into a unit sphere; size in LDU (0.4 mm) kept for the label
    const k = scale / 32767, p = new Float32Array(nv * 3), lo = [1e9, 1e9, 1e9], hi = [-1e9, -1e9, -1e9];
    let r = 0;
    for (let i = 0; i < nv * 3; i++) {
      const v = p[i] = qp[i] * k, a = i % 3;
      if (v < lo[a]) lo[a] = v;
      if (v > hi[a]) hi[a] = v;
    }
    for (let i = 0; i < nv; i++) r = Math.max(r, Math.hypot(p[i * 3], p[i * 3 + 1], p[i * 3 + 2]));
    for (let i = 0; i < nv * 3; i++) p[i] /= r;
    const mm = [0, 1, 2].map((a) => (hi[a] - lo[a]) * 0.4);
    // face normals, then each corner gets the average of the faces round it that aren't across a crease
    const fn = new Float32Array(nt * 3), fu = new Float32Array(nt * 3);
    for (let t = 0; t < nt; t++) {
      const [a, b, c] = [idx[t * 3], idx[t * 3 + 1], idx[t * 3 + 2]];
      const pa = [p[a * 3], p[a * 3 + 1], p[a * 3 + 2]];
      const n = cross(sub([p[b * 3], p[b * 3 + 1], p[b * 3 + 2]], pa), sub([p[c * 3], p[c * 3 + 1], p[c * 3 + 2]], pa));
      fn.set(n, t * 3);
      fu.set(norm(n), t * 3);
    }
    const start = new Uint32Array(nv + 1);
    for (let i = 0; i < nt * 3; i++) start[idx[i] + 1]++;
    for (let i = 0; i < nv; i++) start[i + 1] += start[i];
    const fill = start.slice(0, nv), around = new Uint32Array(nt * 3);
    for (let i = 0; i < nt * 3; i++) around[fill[idx[i]]++] = (i / 3) | 0;
    const pos = new Float32Array(nt * 9), nor = new Float32Array(nt * 9), col = new Uint8Array(nt * 12);
    for (let t = 0; t < nt; t++) {
      const ux = fu[t * 3], uy = fu[t * 3 + 1], uz = fu[t * 3 + 2], ci = tc[t] * 4;
      for (let c = 0; c < 3; c++) {
        const v = idx[t * 3 + c], o = (t * 3 + c) * 3;
        let x = 0, y = 0, z = 0;
        for (let j = start[v]; j < start[v + 1]; j++) {
          const u = around[j];
          if (ux * fu[u * 3] + uy * fu[u * 3 + 1] + uz * fu[u * 3 + 2] >= CREASE) {
            x += fn[u * 3]; y += fn[u * 3 + 1]; z += fn[u * 3 + 2];
          }
        }
        const l = Math.hypot(x, y, z) || 1;
        pos[o] = p[v * 3]; pos[o + 1] = p[v * 3 + 1]; pos[o + 2] = p[v * 3 + 2];
        nor[o] = x / l; nor[o + 1] = y / l; nor[o + 2] = z / l;
        if (ci) {                         // entry 0 stays (0,0,0,0): the part's own colour, set per draw
          col.set(pal.subarray(ci, ci + 3), (t * 3 + c) * 4);
          col[(t * 3 + c) * 4 + 3] = 255;
        }
      }
    }
    const edges = new Float32Array(ne * 6);
    for (let i = 0; i < ne * 6; i++) edges[i] = qe[i] * k / r;
    return { pos, nor, col, edges, n: nt * 3, ne: ne * 2, mm };
  }

  // ------------------------------------------------------------ the viewer (made once)
  let V = null;
  function make() {
    const root = document.createElement("div");
    root.className = "v3";
    root.innerHTML = `
      <div class="v3-stage"><canvas></canvas>
        <p class="v3-msg muted"></p>
        <p class="v3-hint">Drag to turn · <b>Ctrl-drag</b>, middle-drag or two fingers to move · scroll or pinch to zoom ·
          <b>Shift-drag</b> (or right-drag) moves the light · double-click resets</p>
        <!-- gauges: turn dial, tilt and zoom slides, pan arrows -->
        <div class="g g-turn" title="Turn: drag round the dial"><svg viewBox="-50 -50 100 100">
          <circle r="44" class="g-ring"/>${Array.from({ length: 24 }, (_, i) =>
            `<line class="g-tick${i % 6 ? "" : " big"}" x1="0" y1="${i % 6 ? -38 : -34}" x2="0" y2="-44" transform="rotate(${i * 15})"/>`).join("")}
          <g class="g-knob"><line x1="0" y1="0" x2="0" y2="-36"/><circle cy="-36" r="6"/></g><circle r="4" class="g-hub"/></svg>
          <span class="g-label">Turn <b class="g-turn-v"></b></span></div>
        <div class="g g-slide g-tilt" title="Tilt: up to look at the top, down to look underneath">
          <span class="g-end">Top</span><div class="g-track"><i class="g-thumb"></i><i class="g-mid"></i></div><span class="g-end">Under</span>
          <span class="g-label">Tilt <b class="g-tilt-v"></b></span></div>
        <div class="g g-slide g-zoom" title="Zoom">
          <button class="g-btn" data-zoom="1" aria-label="Zoom in">+</button><div class="g-track"><i class="g-thumb"></i></div>
          <button class="g-btn" data-zoom="-1" aria-label="Zoom out">−</button>
          <span class="g-label"><b class="g-zoom-v"></b></span></div>
        <div class="g g-pan" title="Move the part (hold an arrow)">
          <button class="g-btn" data-pan="0,1" aria-label="Move up">▲</button>
          <button class="g-btn" data-pan="-1,0" aria-label="Move left">◀</button>
          <button class="g-btn g-centre" data-pan="0,0" title="Centre it again" aria-label="Centre">⌖</button>
          <button class="g-btn" data-pan="1,0" aria-label="Move right">▶</button>
          <button class="g-btn" data-pan="0,-1" aria-label="Move down">▼</button></div>
      </div>
      <div class="v3-controls">
        <div class="v3-pad" title="Drag the sun: the middle is light from where you stand, the dashed ring is from the side, beyond it from behind">
          <i class="v3-ring"></i><span class="v3-sun"></span></div>
        <div class="v3-col">
          <div class="v3-sliders">
            <label title="How bright the sun is">Light <input type="range" class="v3-power" min="0" max="250" step="5"></label>
            <label title="Soft light from all round, so the shadowed side isn't black">Fill <input type="range" class="v3-fill" min="0" max="100" step="5"></label></div>
          <div class="v3-views">${["front", "back", "left", "right", "top", "bottom"].map((v) =>
            `<button data-view="${v}">${v[0].toUpperCase() + v.slice(1)}</button>`).join("")}
            <button data-view="home" title="The starting view">Reset</button></div>
          <div class="v3-toggles">
            <label><input type="checkbox" class="v3-spin"> Spin</label>
            <label><input type="checkbox" class="v3-shadows"> Shadows</label>
            <label><input type="checkbox" class="v3-edges"> Outlines</label>
            <span class="v3-size muted small"></span></div>
        </div>
      </div>`;
    const q = (s) => root.querySelector(s);
    const canvas = q("canvas");
    const gl = canvas.getContext("webgl2", { antialias: true, alpha: true, premultipliedAlpha: false });
    const prog = (vs, fs) => {
      const p = gl.createProgram();
      for (const [t, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
        const s = gl.createShader(t);
        gl.shaderSource(s, src); gl.compileShader(s);
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
        gl.attachShader(p, s);
      }
      gl.bindAttribLocation(p, 0, "aPos"); gl.bindAttribLocation(p, 1, "aNor"); gl.bindAttribLocation(p, 2, "aCol");
      gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
      const u = {};
      for (let i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i++) {
        const n = gl.getActiveUniform(p, i).name;
        u[n] = gl.getUniformLocation(p, n);
      }
      return { p, u };
    };
    const P = { main: prog(VS, FS), depth: prog(VS_DEPTH, FS_DEPTH), line: prog(VS_DEPTH, FS_LINE) };
    // shadow map: depth seen from the light
    const SM = 2048, smTex = gl.createTexture(), smFb = gl.createFramebuffer();
    gl.bindTexture(gl.TEXTURE_2D, smTex);
    gl.texStorage2D(gl.TEXTURE_2D, 1, gl.DEPTH_COMPONENT24, SM, SM);
    for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR],
      [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE],
      [gl.TEXTURE_COMPARE_MODE, gl.COMPARE_REF_TO_TEXTURE], [gl.TEXTURE_COMPARE_FUNC, gl.LEQUAL]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
    gl.bindFramebuffer(gl.FRAMEBUFFER, smFb);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, smTex, 0);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);

    const st = {
      yaw: VIEWS.home[1], pitch: VIEWS.home[0], zoom: 1, pan: [0, 0], mesh: null, main: [0.6, 0.6, 0.6], trans: false, spin: prefs.get("spin", false),
      light: prefs.get("light", [-0.2, 0.26]),          // where the sun sits on the pad, -1..1
      power: prefs.get("power", 120), fill: prefs.get("fill", 35),
      shadows: prefs.get("shadows", true), edges: prefs.get("edges", false), dirty: true, running: false,
    };
    const buffers = { vao: gl.createVertexArray(), lvao: gl.createVertexArray(), bufs: [] };

    function upload(m) {
      for (const b of buffers.bufs) gl.deleteBuffer(b);
      buffers.bufs = [];
      const attr = (vao, loc, data, size, type, normed) => {
        gl.bindVertexArray(vao);
        const b = gl.createBuffer();
        buffers.bufs.push(b);
        gl.bindBuffer(gl.ARRAY_BUFFER, b);
        gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
        gl.enableVertexAttribArray(loc);
        gl.vertexAttribPointer(loc, size, type, normed, 0, 0);
      };
      attr(buffers.vao, 0, m.pos, 3, gl.FLOAT, false);
      attr(buffers.vao, 1, m.nor, 3, gl.FLOAT, false);
      attr(buffers.vao, 2, m.col, 4, gl.UNSIGNED_BYTE, true);
      attr(buffers.lvao, 0, m.edges, 3, gl.FLOAT, false);
      gl.bindVertexArray(null);
    }

    // the pad position -> a direction: the middle is "from the camera", the rim 150° round (behind)
    function lightDir() {
      const [x, y] = st.light, r = Math.hypot(x, y);
      if (r < 1e-4) return [0, 0, 1];
      const a = Math.min(r, 1) * (150 * Math.PI / 180);
      return [Math.sin(a) * x / r, Math.sin(a) * y / r, Math.cos(a)];
    }

    function draw() {
      st.dirty = false;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = Math.round(canvas.clientWidth * dpr), h = Math.round(canvas.clientHeight * dpr);
      if (!w || !h) return;
      if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
      gl.clearColor(0, 0, 0, 0);
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.viewport(0, 0, w, h);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      const m = st.mesh;
      if (!m) return;
      const fov = 30 * Math.PI / 180, asp = w / h;
      const fit = 1.08 / Math.sin(fov / 2) / Math.min(1, asp), dist = fit / st.zoom;
      const cam = [0, 0, dist];
      const T = new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, st.pan[0], st.pan[1], 0, 1]);   // moved on screen
      const VP = mul(mul(perspective(fov, asp, Math.max(0.05, dist - 1.2), dist + 1.2), T), lookAt(cam, [0, 0, 0], [0, 1, 0]));
      st.unitPx = h / dpr / 2 / (Math.tan(fov / 2) * dist);   // screen px per unit at the part's centre, for panning
      const L = lightDir(), up = Math.abs(L[1]) > 0.95 ? [1, 0, 0] : [0, 1, 0];
      const LVP = mul(ortho(1.02, 0.5, 3.5), lookAt(L.map((v) => v * 2), [0, 0, 0], up));
      const R4 = to4(mul3(rot("x", st.pitch), rot("y", st.yaw)));   // turntable: turn about its up, then tilt
      gl.enable(gl.DEPTH_TEST);
      gl.bindVertexArray(buffers.vao);
      if (st.shadows) {
        gl.bindFramebuffer(gl.FRAMEBUFFER, smFb);
        gl.viewport(0, 0, SM, SM);
        gl.clear(gl.DEPTH_BUFFER_BIT);
        gl.colorMask(false, false, false, false);
        gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(2, 3);
        gl.useProgram(P.depth.p);
        gl.uniformMatrix4fv(P.depth.u.uM, false, mul(LVP, R4));
        gl.drawArrays(gl.TRIANGLES, 0, m.n);
        gl.colorMask(true, true, true, true);
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
        gl.viewport(0, 0, w, h);
      }
      const u = P.main.u;
      gl.useProgram(P.main.p);
      gl.uniformMatrix4fv(u.uR, false, R4);
      gl.uniformMatrix4fv(u.uVP, false, VP);
      gl.uniformMatrix4fv(u.uLVP, false, LVP);
      gl.uniform3fv(u.uL, L);
      gl.uniform3fv(u.uCam, cam);
      gl.uniform3fv(u.uMain, st.main);
      gl.uniform1f(u.uSun, st.power / 100);
      gl.uniform1f(u.uFill, st.fill / 100);
      gl.uniform1f(u.uShadows, st.shadows ? 1 : 0);
      gl.uniform1f(u.uAlpha, st.trans ? 0.6 : 1);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, smTex);
      gl.uniform1i(u.uSM, 0);
      gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(1, 1);   // outlines sit on top
      if (st.trans) {             // see-through parts: far side first, then near side
        gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
        gl.enable(gl.CULL_FACE);
        for (const f of [gl.FRONT, gl.BACK]) { gl.cullFace(f); gl.drawArrays(gl.TRIANGLES, 0, m.n); }
        gl.disable(gl.CULL_FACE); gl.disable(gl.BLEND);
      } else {
        gl.drawArrays(gl.TRIANGLES, 0, m.n);
      }
      gl.disable(gl.POLYGON_OFFSET_FILL);
      if (st.edges && m.ne) {
        const lum = 0.299 * st.main[0] + 0.587 * st.main[1] + 0.114 * st.main[2];
        gl.useProgram(P.line.p);
        gl.uniformMatrix4fv(P.line.u.uM, false, mul(VP, R4));
        gl.uniform3fv(P.line.u.uC, lum < 0.15 ? [0.38, 0.38, 0.4] : st.main.map((v) => v * 0.28));
        gl.bindVertexArray(buffers.lvao);
        gl.drawArrays(gl.LINES, 0, m.ne);
      }
      gl.bindVertexArray(null);
    }

    let last = 0;
    function frame(t) {
      if (!root.getClientRects().length) { st.running = false; return; }   // dialog closed: rests till shown again
      if (st.spin) {
        const dt = last ? Math.min(t - last, 100) : 16;
        st.yaw = wrap(st.yaw + dt * 0.0006);
        st.dirty = true;
      }
      last = t;
      if (st.dirty) { draw(); gauges(); }
      requestAnimationFrame(frame);
    }
    const kick = () => { st.dirty = true; if (!st.running) { st.running = true; last = 0; requestAnimationFrame(frame); } };
    new ResizeObserver(kick).observe(canvas);

    // ---------------- controls
    const sun = q(".v3-sun"), pad = q(".v3-pad");
    function placeSun() {
      sun.style.left = `${50 + st.light[0] * 50}%`;
      sun.style.top = `${50 - st.light[1] * 50}%`;
      sun.classList.toggle("behind", Math.hypot(...st.light) > 0.6);
    }
    function setLight(x, y) {
      const r = Math.hypot(x, y);
      if (r > 1) { x /= r; y /= r; }
      st.light = [x, y];
      prefs.set("light", st.light);
      placeSun();
      kick();
    }
    const padAt = (ev) => {
      const b = pad.getBoundingClientRect();
      setLight((ev.clientX - b.left) / b.width * 2 - 1, -((ev.clientY - b.top) / b.height * 2 - 1));
    };
    pad.addEventListener("pointerdown", (ev) => { pad.setPointerCapture(ev.pointerId); padAt(ev); ev.preventDefault(); });
    pad.addEventListener("pointermove", (ev) => { if (pad.hasPointerCapture(ev.pointerId)) padAt(ev); });

    for (const [cls, key] of [[".v3-power", "power"], [".v3-fill", "fill"]]) {
      const el = q(cls);
      el.value = st[key];
      el.addEventListener("input", () => { st[key] = +el.value; prefs.set(key, st[key]); kick(); });
    }
    for (const [cls, key] of [[".v3-spin", "spin"], [".v3-shadows", "shadows"], [".v3-edges", "edges"]]) {
      const el = q(cls);
      el.checked = st[key];
      el.addEventListener("change", () => { st[key] = el.checked; prefs.set(key, st[key]); kick(); });
    }
    const spinBox = q(".v3-spin");
    const stopSpin = () => { if (st.spin) { st.spin = false; spinBox.checked = false; prefs.set("spin", false); } };
    q(".v3-views").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-view]");
      if (!b) return;
      [st.pitch, st.yaw] = VIEWS[b.dataset.view];
      if (b.dataset.view === "home") { st.zoom = 1; st.pan = [0, 0]; }
      if (b.dataset.view !== "home") stopSpin();
      kick();
    });

    // turning (drag), light (shift- or right-drag), zoom (wheel, pinch)
    const pts = new Map();
    let pinch = 0;
    canvas.addEventListener("contextmenu", (ev) => ev.preventDefault());
    canvas.addEventListener("pointerdown", (ev) => {
      canvas.setPointerCapture(ev.pointerId);
      root.classList.add("used");                       // the hint has done its job
      pts.set(ev.pointerId, { x: ev.clientX, y: ev.clientY, light: ev.shiftKey || ev.button === 2,
        pan: ev.ctrlKey || ev.metaKey || ev.altKey || ev.button === 1 });
      if (pts.size === 2) { const [a, b] = [...pts.values()]; pinch = Math.hypot(a.x - b.x, a.y - b.y); }
      ev.preventDefault();
    });
    canvas.addEventListener("pointermove", (ev) => {
      const p = pts.get(ev.pointerId);
      if (!p) return;
      if (pts.size === 2) {
        const o = [...pts.entries()].find(([k]) => k !== ev.pointerId)[1];
        const d = Math.hypot(ev.clientX - o.x, ev.clientY - o.y);
        if (pinch) setZoom(st.zoom * d / pinch);
        pinch = d;
        panBy((ev.clientX - p.x) / 2, (ev.clientY - p.y) / 2);   // the pair's midpoint moves half as far
      } else if (p.light) {
        const b = canvas.getBoundingClientRect(), s = Math.min(b.width, b.height) / 2;
        setLight((ev.clientX - b.left - b.width / 2) / s, -(ev.clientY - b.top - b.height / 2) / s);
      } else if (p.pan) {
        panBy(ev.clientX - p.x, ev.clientY - p.y);
      } else {
        const dx = ev.clientX - p.x, dy = ev.clientY - p.y;
        st.yaw = wrap(st.yaw + dx * 0.01);
        st.pitch = clampTilt(st.pitch + dy * 0.01);
        if (dx || dy) stopSpin();
      }
      p.x = ev.clientX; p.y = ev.clientY;
      kick();
    });
    const up = (ev) => { pts.delete(ev.pointerId); pinch = 0; };
    canvas.addEventListener("pointerup", up);
    canvas.addEventListener("pointercancel", up);
    canvas.addEventListener("wheel", (ev) => {
      ev.preventDefault();
      setZoom(st.zoom * Math.exp(-ev.deltaY * 0.0015));
    }, { passive: false });
    canvas.addEventListener("dblclick", () => { [st.pitch, st.yaw] = VIEWS.home; st.zoom = 1; st.pan = [0, 0]; kick(); });

    // ---------------- gauges on the picture
    const ZMIN = 0.5, ZMAX = 6;
    function setZoom(z) { st.zoom = Math.min(ZMAX, Math.max(ZMIN, z)); kick(); }
    function panBy(dx, dy) {          // screen px -> clip space shift (the part follows the pointer)
      const b = canvas.getBoundingClientRect();
      st.pan = [st.pan[0] + dx * 2 / b.width, st.pan[1] - dy * 2 / b.height].map((v) => Math.max(-1.5, Math.min(1.5, v)));
      kick();
    }
    const deg = (a) => `${Math.round(a * 180 / Math.PI)}°`;
    function gauges() {
      q(".g-knob").setAttribute("transform", `rotate(${st.yaw * 180 / Math.PI})`);
      q(".g-turn-v").textContent = deg(st.yaw);
      q(".g-tilt .g-thumb").style.top = `${50 - st.pitch / HALF * 50}%`;
      q(".g-tilt-v").textContent = deg(st.pitch);
      q(".g-zoom .g-thumb").style.top = `${100 - Math.log(st.zoom / ZMIN) / Math.log(ZMAX / ZMIN) * 100}%`;
      q(".g-zoom-v").textContent = `${Math.round(st.zoom * 100)}%`;
      q(".g-centre").disabled = !st.pan[0] && !st.pan[1];
    }
    // drag on a gauge: pointer capture, value from the pointer position
    function dragOn(el, at) {
      el.addEventListener("pointerdown", (ev) => {
        if (ev.target.closest("button")) return;
        el.setPointerCapture(ev.pointerId); at(ev); stopSpin(); ev.preventDefault();
        root.classList.add("used");
      });
      el.addEventListener("pointermove", (ev) => { if (el.hasPointerCapture(ev.pointerId)) at(ev); });
    }
    dragOn(q(".g-turn svg"), (ev) => {
      const b = ev.currentTarget.getBoundingClientRect();
      st.yaw = wrap(Math.atan2(ev.clientX - b.left - b.width / 2, -(ev.clientY - b.top - b.height / 2)));
      kick();
    });
    const along = (ev, track) => { const b = track.getBoundingClientRect(); return Math.max(0, Math.min(1, (ev.clientY - b.top) / b.height)); };
    const tiltTrack = q(".g-tilt .g-track"), zoomTrack = q(".g-zoom .g-track");
    dragOn(tiltTrack, (ev) => { st.pitch = (0.5 - along(ev, tiltTrack)) * 2 * HALF; kick(); });
    dragOn(zoomTrack, (ev) => setZoom(ZMIN * Math.pow(ZMAX / ZMIN, 1 - along(ev, zoomTrack))));
    // buttons: zoom steps; pan arrows repeat while held
    let holdTimer = null;
    const stopHold = () => { clearInterval(holdTimer); holdTimer = null; };
    root.addEventListener("pointerdown", (ev) => {
      const b = ev.target.closest("[data-zoom], [data-pan]");
      if (!b) return;
      ev.preventDefault();
      root.classList.add("used");
      if (b.dataset.zoom) { setZoom(st.zoom * (+b.dataset.zoom > 0 ? 1.25 : 0.8)); return; }
      const [x, y] = b.dataset.pan.split(",").map(Number);
      if (!x && !y) { st.pan = [0, 0]; kick(); return; }
      const step = () => panBy(x * 8, -y * 8);   // the part moves the way the arrow points
      step();
      stopHold();
      holdTimer = setInterval(step, 40);
    });
    for (const t of ["pointerup", "pointercancel", "pointerleave"]) root.addEventListener(t, stopHold);
    placeSun();

    let token = 0;
    async function load(url, hex, trans) {
      const my = ++token, msg = q(".v3-msg");
      const h = (hex || "#999999").replace("#", "");
      st.main = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255);
      st.trans = !!trans;
      msg.textContent = "Loading the 3D model…";
      try {
        const m = decode(await fetchMesh(url));
        if (my !== token) return null;
        msg.textContent = "";
        upload(m);
        st.mesh = m;
        const [x, y, z] = m.mm, f = (v) => (Math.round(v * 10) / 10).toString();
        q(".v3-size").textContent = `${f(Math.max(x, z))} × ${f(Math.min(x, z))} mm, ${f(y)} mm tall`;
        q(".v3-size").title = "Size of the model as it stands (studs included); a stud is 8 mm across";
        kick();
        return m.mm;
      } catch (e) {
        if (my === token) { msg.textContent = "Couldn't load the 3D model."; st.mesh = null; kick(); }
        return null;
      }
    }
    return { root, load, kick };
  }

  window.View3D = {
    ok: true,
    el() { V = V || make(); return V.root; },
    load(url, hex, trans) { V = V || make(); return V.load(url, hex, trans); },
  };
})();
