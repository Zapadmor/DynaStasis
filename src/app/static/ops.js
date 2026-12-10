// Habillage « Ops » : une forteresse vue de haut, une aile par pilier, cinq anneaux de 20 points dorés jusqu'au score.
// Chargé avant vitruve.js, qui garde la navigation, le focus et le repli. Même repère : origine au centre, y vers le bas.
window.dessinOps = (gl) => {
  const PROJ = `uniform vec2 centre, vue; uniform float unite;
vec4 projeter(vec3 p, out vec2 plan){ // caméra inclinée, légère perspective
  float t = p.y * 0.9 + p.z * 0.436, s = 24.0 / (24.0 - t);
  plan = vec2(p.x, p.z * 0.9 - p.y * 0.436) * s;
  return vec4((centre + vec2(plan.x, -plan.y) * unite) / vue * 2.0 - 1.0, -t / 20.0, 1.0); }`
  const LUEUR = `uniform vec3 sillon[20];
float eclat(vec2 v){ float l = 0.0; for(int i = 0; i < 20; i++){ vec2 m = v - sillon[i].xy; l = max(l, sillon[i].z * exp(-dot(m, m) * 1.2)); } return l; }`
  // genre : 0 à 4 mur d'un anneau, 10 à 14 son trait doré, 20 cour, 21 bloc central
  const VOLUME = [`#version 300 es
layout(location=0) in vec3 p; layout(location=1) in vec3 n; layout(location=2) in vec3 info; ${PROJ}
uniform float nb, tourne, voile; uniform float scores[8], levee[8], bloc;
out vec2 plan; out vec3 nor; flat out float genre, sc, haut; out float bras;
void main(){
  int i = int(info.x); genre = info.y; bras = info.z; sc = scores[i]; haut = genre < 20.0 ? levee[i] : genre > 20.5 ? bloc : 0.0;
  float a = 6.28318 * (info.x / nb + tourne), c = cos(a), s = sin(a); mat2 m = mat2(c, s, -s, c);
  vec3 q = vec3(0.0, p.y * (sc < 0.0 && genre < 20.0 ? 0.15 : 1.0) * voile + 0.35 * haut, 0.0); q.xz = m * p.xz; nor = n; nor.xz = m * n.xz;
  gl_Position = projeter(q, plan);
}`, `#version 300 es
precision highp float; in vec2 plan; in vec3 nor; flat in float genre, sc, haut; in float bras; out vec4 sortie; ${LUEUR}
uniform vec3 corps, arete, dalle, or, vif; uniform float ecrit, voile, ambiance, cle;
void main(){
  bool trait = genre > 9.5 && genre < 15.0;
  if(trait && bras > clamp(sc * 5.0 - (genre - 10.0), 0.0, 1.0) * ecrit - 0.001) discard;
  vec3 c = genre > 20.5 ? mix(or, vif, 0.35 * haut) : genre > 19.5 ? dalle : mix(corps, arete, 0.6 * haut);
  float l = eclat(plan);
  c = trait ? mix(corps, or, voile) : c * (ambiance + cle * max(0.0, dot(normalize(nor), vec3(-0.453, 0.815, 0.362))));
  sortie = vec4(mix(c, vif, l * (trait ? 0.85 : 0.28)), 1.0);
}`]
  const SOL = [`#version 300 es
layout(location=0) in vec3 p; void main(){ gl_Position = vec4(p.xy, 0.9999, 1.0); }`, `#version 300 es
precision highp float; out vec4 sortie; uniform vec2 centre, vue; uniform float unite, o; uniform vec3 filet, or; ${LUEUR}
float ligne(float x, float l){ float w = fwidth(x); return 1.0 - smoothstep(l * w, (l + 1.0) * w, abs(fract(x - 0.5) - 0.5)); }
void main(){
  vec2 e = vec2(gl_FragCoord.x - centre.x, centre.y - gl_FragCoord.y) / unite;
  float z = 24.0 * e.y / (21.6 + 0.436 * e.y), s = 24.0 / (24.0 - 0.436 * z); vec2 v = vec2(e.x / s, z);
  float r = length(v), a = atan(v.y, v.x), w = fwidth(r);
  float g = 0.16 * max(ligne(v.x, 0.3), ligne(v.y, 0.3)) + 0.22 * max(ligne(v.x / 5.0, 0.4), ligne(v.y / 5.0, 0.4));
  float c = max(1.0 - smoothstep(0.5 * w, 1.6 * w, abs(r - 6.3)), 1.0 - smoothstep(0.5 * w, 1.6 * w, abs(r - 8.5)));
  float d = a / 6.28318 * 72.0, t = (1.0 - smoothstep(0.02, 0.05, abs(fract(d + 0.5) - 0.5))) * step(6.3, r) * step(r, mod(floor(d + 0.5), 6.0) < 0.5 ? 6.65 : 6.45);
  float b = pow(mod(a - o * 0.5236, 6.28318) / 6.28318, 9.0) * step(r, 8.5), l = eclat(e); // balayage en 12 s
  vec2 bord = min(gl_FragCoord.xy, vue - gl_FragCoord.xy) / unite;
  float k = max(max(g, 0.55 * c), 0.7 * t), al = (k * (1.0 + b + 2.0 * l) + 0.13 * b + 0.07 * l) * smoothstep(0.0, 1.6, min(bord.x, bord.y));
  al = clamp(al, 0.0, 1.0); sortie = vec4(mix(filet, or, clamp(b * 1.5 + l, 0.0, 1.0)) * al, al);
}`]
  const compiler = ([s, f]) => {
    const p = gl.createProgram()
    for (const [type, source] of [[gl.VERTEX_SHADER, s], [gl.FRAGMENT_SHADER, f]]) {
      const x = gl.createShader(type)
      gl.shaderSource(x, source); gl.compileShader(x); gl.attachShader(p, x)
      if (!gl.getShaderParameter(x, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(x))
    }
    gl.linkProgram(p)
    const lieux = {}
    return { p, u: (nom) => (lieux[nom] ??= gl.getUniformLocation(p, nom)) }
  }
  const volume = compiler(VOLUME), sol = compiler(SOL)

  // ── Géométrie : elle ne dépend que du nombre d'ailes ──
  const extruder = (v, contour, faces, y0, y1, info) => {
    const pt = ([x, y, b = 0], h, n) => v.push(x, h, -y, ...n, info[0], info[1], b)
    for (const f of faces) for (const k of f) pt(contour[k], y1, [0, 1, 0])
    if (y1 - y0 > 0.03) contour.forEach((a, k) => {
      const b = contour[(k + 1) % contour.length], l = Math.hypot(b[0] - a[0], b[1] - a[1]), n = [-(b[1] - a[1]) / l, 0, -(b[0] - a[0]) / l]
      for (const [q, h] of [[a, y0], [b, y0], [b, y1], [a, y0], [b, y1], [a, y1]]) pt(q, h, n)
    })
  }
  // Chevron autour d'un sommet, parcouru dans le sens horaire : deux bras qui s'arrêtent avant le milieu des côtés
  const chevron = (v, n, i, genre, R, ep, y0, y1, jeu) => {
    const C = Math.cos(Math.PI / n), S = Math.sin(Math.PI / n), l = R * S - jeu / 2
    const bout = (s) => [s * l * C, R - l * S, 1], dedans = (s) => [s * (l * C - ep * C * S), R - l * S - ep * C * C, 1]
    extruder(v, [[0, R], bout(1), dedans(1), [0, R - ep], dedans(-1), bout(-1)], [[0, 1, 2], [0, 2, 3], [0, 3, 4], [0, 4, 5]], y0, y1, [i, genre])
  }
  const polygone = (v, n, R, y0, y1, genre) => {
    const c = Array.from({ length: n }, (_, k) => [R * Math.sin((2 * Math.PI * k) / n), R * Math.cos((2 * Math.PI * k) / n)])
    extruder(v, c, c.slice(2).map((_, k) => [0, k + 1, k + 2]), y0, y1, [0, genre])
  }
  const tampon = (donnees) => {
    const vao = gl.createVertexArray(); gl.bindVertexArray(vao)
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(donnees), gl.STATIC_DRAW)
    for (let k = 0; k < 3; k++) { gl.enableVertexAttribArray(k); gl.vertexAttribPointer(k, 3, gl.FLOAT, false, 36, 12 * k) }
    return { vao, n: donnees.length / 9 }
  }
  const formes = {}, plein = tampon([-1, -1, 3, -1, -1, 3].flatMap((x, k, t) => (k % 2 ? [] : [x, t[k + 1], 0, 0, 0, 0, 0, 0, 0])))
  const forme = (n) => (formes[n] ??= (() => {
    const v = []
    polygone(v, n, 1.6, 0, 0.06, 20); polygone(v, n, 0.6, 0.06, 0.56, 21)
    for (let i = 0; i < n; i++) for (let k = 0; k < 5; k++) {
      const R = 2.35 + 0.65 * k, h = 0.58 + 0.05 * k
      chevron(v, n, i, k, R, 0.47, 0, h, 0.28); chevron(v, n, i, 10 + k, R - 0.18, 0.11, h, h + 0.015, 0.48)
    }
    return tampon(v)
  })())

  const rvb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
  const TEINTES = {
    sombre: { corps: "#59595d", arete: "#a09d94", dalle: "#1b1b1d", or: "#c6a664", vif: "#fff0c2", filet: "#6c685f", ambiance: 0.28, cle: 0.72 },
    clair: { corps: "#f4f0e6", arete: "#e6d3a3", dalle: "#efe9dc", or: "#b08a36", vif: "#ffb52e", filet: "#a3977e", ambiance: 0.62, cle: 0.44 },
  }
  const levee = new Float32Array(10) // huit ailes, puis le bloc central (9)
  /** Dessine une image ; renvoie vrai tant qu'une aile monte ou descend. */
  return ({ cadre, largeur, hauteur, valeurs, vise, o, ecrit, tourne, voile, sombre, sillon, terrain, calme }) => {
    const c = TEINTES[sombre ? "sombre" : "clair"], n = Math.max(3, valeurs.length), f = forme(n)
    let bouge = false
    levee.forEach((h, i) => { const but = i === vise ? 1 : 0; levee[i] = calme || Math.abs(but - h) < 0.01 ? but : h + (but - h) * 0.22; bouge ||= levee[i] !== but })
    gl.viewport(0, 0, largeur, hauteur); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
    const commun = ({ p, u }) => {
      gl.useProgram(p); gl.uniform2f(u("centre"), cadre.cx * cadre.dpr, hauteur - cadre.cy * cadre.dpr); gl.uniform2f(u("vue"), largeur, hauteur)
      gl.uniform1f(u("unite"), cadre.unite * cadre.dpr); gl.uniform3fv(u("sillon[0]"), sillon); gl.uniform3fv(u("or"), rvb(c.or))
    }
    if (terrain) {
      commun(sol); gl.uniform1f(sol.u("o"), o); gl.uniform3fv(sol.u("filet"), rvb(c.filet))
      gl.disable(gl.DEPTH_TEST); gl.bindVertexArray(plein.vao); gl.drawArrays(gl.TRIANGLES, 0, 3)
    }
    commun(volume)
    for (const nom of ["corps", "arete", "dalle", "vif"]) gl.uniform3fv(volume.u(nom), rvb(c[nom]))
    for (const [nom, x] of Object.entries({ nb: n, tourne, voile, ecrit, ambiance: c.ambiance, cle: c.cle })) gl.uniform1f(volume.u(nom), x)
    gl.uniform1fv(volume.u("scores[0]"), [...valeurs, ...Array(8).fill(-1)].slice(0, 8)); gl.uniform1fv(volume.u("levee[0]"), levee.subarray(0, 8)); gl.uniform1f(volume.u("bloc"), levee[9])
    gl.enable(gl.DEPTH_TEST); gl.bindVertexArray(f.vao); gl.drawArrays(gl.TRIANGLES, 0, f.n)
    return bouge
  }
}
