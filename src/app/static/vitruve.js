// Homme de Vitruve : encre de Léonard, anneau écrit de sa main et encré jusqu'au score.
// Deux faces : les piliers, et le focus (sujets, puis horloge). On passe de l'une à l'autre en tournant l'anneau.
// Repère du dessin : origine au centre du cercle, y vers le bas, rayon du cercle R = 4,5.
const R = 4.5, COTE = 4500 / 430
const POINTS = [[502, 222], [805, 252], [705, 862], [302, 862], [202, 252]].map(([x, y]) => [(x / 1000 - 0.503) * COTE, (y / 1000 - 0.506) * COTE])
const LARGE = [[0, -5.95], [6.45, -1.98], [5.2, 4.5], [-5.2, 4.5], [-6.45, -1.98]]
const REDUIT = [[0, -6], [7, -1.98], [7.6, 4.6], [-7.2, 4.6], [-7, -1.98]]
const ETROIT = [[0, -6], [4.5, -5], [4.2, 6], [-4.2, 6], [-4.5, -5]]
// Écran étroit : huit places au-dessus et au-dessous du cercle, dans le sens horaire
const ETROIT_FOCUS = [[0, -6.5], [3.7, -6.5], [4.3, 5.5], [3.7, 6.9], [0, 6.9], [-3.7, 6.9], [-4.3, 5.5], [-3.7, -6.5]]
const NS = "http://www.w3.org/2000/svg"
const CALME = matchMedia("(prefers-reduced-motion: reduce)")

const SOMMETS = "#version 300 es\nin vec2 p; void main(){ gl_Position = vec4(p, 0.0, 1.0); }"
const FRAGMENTS = `#version 300 es
precision highp float; out vec4 sortie;
uniform sampler2D encre, ecriture; uniform vec2 centre; uniform float unite, o, ecrit, vise, nb, decal, tourne, voile; uniform float scores[8]; uniform vec3 trait, ocre, vide; uniform vec2 point; uniform vec3 sillon[20], vif, halo;
float ligne(float d, float l){ float w = fwidth(d); return 1.0 - smoothstep(l, l + w, abs(d)); }
void main(){
  vec2 vP = vec2(gl_FragCoord.x - centre.x, centre.y - gl_FragCoord.y) / unite;
  float r = length(vP), tour = fract(atan(vP.x, -vP.y) / 6.28318 + 1.0);
  float echo = exp(-fract(fract(o / 60.0) - tour + 1.0) * 21.0); // une lueur fait le tour en une minute
  float lueur = 0.0; // passage de la souris : x, y, force qui décroît
  for(int i = 0; i < 20; i++){ vec2 m = vP - sillon[i].xy; lueur = max(lueur, sillon[i].z * exp(-dot(m, m) * 1.5)); }
  vec2 d = vP - vec2(0.0, -0.9), q = vP - d * vec2(0.022, 0.012) * sin(o * 1.25) * exp(-dot(d, d) * 0.5); // le torse respire
  vec2 uv = vec2(q.x, -q.y) / ${COTE.toFixed(4)} + vec2(0.503, 0.494);
  float e = clamp(texture(encre, uv, -0.6).r * 1.35, 0.0, 1.0) * step(abs(uv.x - 0.5), 0.5) * step(abs(uv.y - 0.5), 0.5);
  float pres = vise < 0.0 ? 0.0 : exp(-dot(vP - point, vP - point) * 0.55);
  vec3 c = mix(trait, ocre, clamp(0.85 * pres + 0.75 * echo, 0.0, 1.0));
  float a = max(e * 0.9, 0.8 * ligne(r - ${R.toFixed(1)}, 0.012));
  // Anneau : nb secteurs, f va de 0 à 1 dans chacun. Le texte ne défile pas : sa longueur encrée est le score.
  float s = fract(tour - tourne + decal + 1.0) * nb, k = floor(s), f = (fract(s) - 0.04) / 0.92, sc = -1.0;
  for(int i = 0; i < 8; i++) if(abs(float(i) - k) < 0.5) sc = scores[i];
  float y = (r - ${(R * 1.06).toFixed(3)} - 0.028 * sin(f * 7.0 - o * 0.55 + k * 1.7) - 0.01 * sin(f * 23.0 + o * 0.9)) / 0.42;
  float t = texture(ecriture, vec2(clamp(f, 0.001, 0.999) * min(1.0, 5.0 / nb), 1.0 - (mod(k, 5.0) + 1.0 - clamp(y, 0.02, 0.98)) / 5.0)).r * step(0.0, f) * step(f, 1.0) * step(0.0, y) * step(y, 1.0) * step(0.0, sc);
  float fin = sc * ecrit, plein = fin <= 0.0 ? 0.0 : 1.0 - smoothstep(fin - 0.01, fin + 0.01, f);
  // Encre fraîche : la plume repasse sur chaque ligne toutes les 16 s, puis l'encre sèche
  float recul = fract(o / 16.0 + k * 0.2) * 1.9 - f, frais = plein * smoothstep(0.0, 0.02, recul) * exp(-max(recul, 0.0) * 5.0);
  frais = max(frais, plein * (1.0 - ecrit) * exp(-(fin - f) * 9.0));
  float ab = clamp(t * (2.0 + 1.4 * frais + 2.5 * lueur), 0.0, 1.0) * mix(0.75, 1.0, plein) * voile;
  c = mix(c, mix(vide, mix(ocre, trait, clamp(frais + (abs(k - vise) < 0.5 ? 1.0 : 0.0), 0.0, 1.0)), plein), ab); a = max(a, ab);
  c = mix(c, vif, lueur * mix(0.6, 1.0, ab));
  float h = lueur * (0.1 + 0.22 * smoothstep(1.3, 0.0, abs(r - 5.0))) * (1.0 - a);
  sortie = vec4(c * a + halo * h, a + h);
}`

const el = (nom, classe, parent) => { const n = document.createElement(nom); n.className = classe; parent.append(n); return n }
const svg = (nom, attrs, parent) => { const n = document.createElementNS(NS, nom); for (const k in attrs) n.setAttribute(k, attrs[k]); parent.append(n); return n }
const rvb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)

function programme(gl) {
  const p = gl.createProgram()
  for (const [type, source] of [[gl.VERTEX_SHADER, SOMMETS], [gl.FRAGMENT_SHADER, FRAGMENTS]]) {
    const s = gl.createShader(type)
    gl.shaderSource(s, source); gl.compileShader(s); gl.attachShader(p, s)
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(s))
  }
  gl.linkProgram(p); gl.useProgram(p)
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer())
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW)
  gl.enableVertexAttribArray(0); gl.bindAttribLocation(p, 0, "p"); gl.vertexAttribPointer(gl.getAttribLocation(p, "p"), 2, gl.FLOAT, false, 0, 0)
  return new Proxy({}, { get: (_, nom) => gl.getUniformLocation(p, nom) })
}

function creer(parent, reduit, cadran, images, ops) {
  const boite = el("div", cadran ? "vitruve vitruve-cadran" : reduit ? "vitruve vitruve-reduit" : "vitruve", parent), toile = el("canvas", "vitruve-toile", boite)
  toile.setAttribute("aria-hidden", "true"); boite.dataset.habillage = ops ? "ops" : "manuscrit"
  const fils = svg("svg", { class: "vitruve-fils", "aria-hidden": "true" }, boite)
  const nav = el("nav", "vitruve-noms", boite); nav.setAttribute("aria-label", "Piliers")
  const pause = el("button", "vitruve-pause", boite); pause.type = "button"
  const coeur = el("span", "vitruve-coeur plume", boite); coeur.setAttribute("aria-hidden", "true") // le bouton équivalent existe ailleurs
  let rotation = 0
  const gl = toile.getContext("webgl2", { alpha: true, premultipliedAlpha: true, antialias: ops })
  const u = gl && !ops && programme(gl), peindre = gl && ops && window.dessinOps(gl)
  // Point visé dans le dessin pour chaque pilier : un membre, ou une aile de la forteresse
  const point = (i) => (i < 0 ? [0, ops ? 0 : -0.6] : ops ? [3.6 * Math.sin((2 * Math.PI * i) / 5), -3.3 * Math.cos((2 * Math.PI * i) / 5)] : POINTS[i])
  const v = { ops, secteurs: [], focus: { sujets: [], active: null }, face: "piliers", tourne: 0, voile: 1, ecart: 0, recul: 0, ouvrir: () => {}, vise: -1, lu: 0, o: 0, ecrit: 0, arret: localStorage.getItem("vitruve-pause") === "1" }
  let image = 0, avant = 0, vu = true, cadre = null, pretes = ops ? 2 : 0, bouge = false

  // Le dessin se clique aussi : une aile ou un secteur, ou le cœur (9). -1 : rien sous la souris.
  const COEUR = 9
  const repere = (e) => { const c = toile.getBoundingClientRect(), k = toile.clientWidth / c.width; return [((e.clientX - c.left) * k - cadre.cx) / cadre.unite, ((e.clientY - c.top) * k - cadre.cy) / cadre.unite] }
  const zone = ([x, y]) => {
    if (!cadre || rotation) return -1
    const n = horloge() ? 5 : v.face === "focus" ? v.focus.sujets.length : v.secteurs.length, pas = (2 * Math.PI) / n
    if (ops) y = (y + 0.26) / 0.9 // caméra inclinée, toits à 0,6
    const a = (Math.atan2(x, -y) + 2 * Math.PI) % (2 * Math.PI), i = Math.round(a / pas) % n
    // Forteresse : distance mesurée en polygone. Homme : le torse, puis tout le disque jusqu'à l'écriture.
    const r = ops ? (Math.hypot(x, y) * Math.cos((a % pas) - pas / 2)) / Math.cos(pas / 2) : Math.hypot(x, y)
    if (ops ? r < 1.75 : Math.hypot(x, y + 0.6) < 1.4) return COEUR
    if (r > (ops ? 5.1 : 5.3) || horloge() || (v.face === "piliers" && !v.secteurs[i].actif)) return -1
    return i
  }
  const viser = (i) => {
    if (i === v.vise) return
    v.vise = i; relancer()
    boite.classList.toggle("vitruve-vise", i >= 0)
    for (const b of nav.children) b.classList.toggle("vise", +b.dataset.place === i && !horloge())
    coeur.classList.toggle("vise", i === COEUR)
  }
  const auCoeur = () => (cadran ? v.montrer(v.face === "focus" ? "piliers" : "focus") : v.face === "focus" ? bascule.click() : reduit ? v.ouvrir("HUB") : entrer(-1, "JOURNAL"))
  v.toucher = (e) => {
    const i = zone(repere(e))
    if (i === COEUR) auCoeur()
    else if (i >= 0) nav.querySelector(`[data-place="${i}"]`)?.click()
  }
  boite.addEventListener("click", (e) => { if (cadre && !e.target.closest("button, a")) v.toucher(e) })

  // Sillon de lumière : les derniers passages de la souris, éteints en une seconde
  let passages = [], dessus = false
  const force = (p, t) => (dessus && p === passages.at(-1) ? 1 : CALME.matches ? 0 : Math.exp(-(t - p.t) / 380))
  const traine = () => { const t = performance.now(), f = new Float32Array(60); passages.forEach((p, i) => f.set([p.x, p.y, force(p, t)], i * 3)); return f }
  const brille = () => { const t = performance.now(); passages = passages.filter((p) => force(p, t) > 0.02); return passages.length > (dessus ? 1 : 0) }
  boite.addEventListener("pointermove", (e) => {
    if (!cadre) return
    const t = performance.now(), [x, y] = repere(e), a = dessus && passages.at(-1)
    const n = a ? Math.min(6, Math.ceil(Math.hypot(x - a.x, y - a.y) / 0.6)) : 1 // geste rapide : points intermédiaires
    if (a && Math.hypot(x - a.x, y - a.y) < 0.3) Object.assign(a, { x, y, t })
    else for (let i = 1; i <= n; i++) passages.push({ x: a ? a.x + ((x - a.x) * i) / n : x, y: a ? a.y + ((y - a.y) * i) / n : y, t })
    passages = passages.slice(-20); dessus = true; relancer()
    if (!e.target.closest(".vitruve-nom, .vitruve-pause, a")) viser(nav.inert ? -1 : zone([x, y]))
  })
  boite.addEventListener("pointerleave", () => { dessus = false; viser(-1); relancer() })

  const horloge = () => v.face === "focus" && v.focus.active
  const minutes = () => Math.max(0, Math.floor((Date.now() - v.debut) / 60000))
  const tiers = (part) => [0, 1, 2, 3, 4].map((i) => Math.max(0, Math.min(1, part * 5 - i)))
  // Longueur encrée de chaque secteur : score, position dans la page, temps de la semaine, ou heure en cours
  const encrage = () => {
    if (horloge()) return tiers((minutes() % 60) / 60)
    if (v.face === "focus") { const max = Math.max(1, ...v.focus.sujets.map((x) => x.minutes)); return v.focus.sujets.map((x) => x.minutes / max) }
    const lu = tiers(v.lu)
    return v.secteurs.map((x, i) => (!x.actif ? -1 : reduit ? lu[i] : (x.score ?? 0) / 100)) // pilier désactivé : secteur vide (-1)
  }
  const immobile = () => reduit || cadran || v.arret || CALME.matches
  const dessiner = () => {
    if (!gl || pretes < 2 || !cadre) return
    const sombre = getComputedStyle(boite).colorScheme.includes("dark")
    if (ops) {
      bouge = peindre({ cadre, largeur: toile.width, hauteur: toile.height, valeurs: encrage(), vise: v.vise, o: v.o, ecrit: immobile() ? 1 : 1 - (1 - v.ecrit) ** 2, tourne: v.tourne, voile: v.voile, sombre, sillon: traine(), terrain: !reduit && !cadran, calme: CALME.matches })
      return
    }
    const [trait, ocre, vide] = sombre ? ["#efe6d3", "#d9bb85", "#5c5345"] : ["#4a2812", "#8a5a12", "#b09a72"]
    gl.viewport(0, 0, toile.width, toile.height); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT)
    gl.uniform1i(u.encre, 0); gl.uniform1i(u.ecriture, 1)
    gl.uniform2f(u.centre, cadre.cx * cadre.dpr, toile.height - cadre.cy * cadre.dpr); gl.uniform1f(u.unite, cadre.unite * cadre.dpr)
    gl.uniform1f(u.o, v.o); gl.uniform1f(u.ecrit, immobile() ? 1 : 1 - (1 - v.ecrit) ** 2); gl.uniform1f(u.vise, v.vise)
    gl.uniform2fv(u.point, v.face === "piliers" ? v.vise === COEUR ? [0, -0.9] : POINTS[Math.max(0, v.vise)] : v.vise === COEUR ? [0, -0.9] : [99, 99])
    const valeurs = encrage()
    gl.uniform1f(u.nb, valeurs.length); gl.uniform1f(u.decal, horloge() ? 0 : 0.5 / valeurs.length)
    gl.uniform1f(u.tourne, v.tourne); gl.uniform1f(u.voile, v.voile)
    gl.uniform1fv(u["scores[0]"], [...valeurs, ...Array(8).fill(-1)].slice(0, 8))
    gl.uniform3fv(u["sillon[0]"], traine()); gl.uniform3fv(u.vif, rvb(sombre ? "#fff0c2" : "#b65a00")); gl.uniform3fv(u.halo, rvb(sombre ? "#e8b95a" : "#ffdc7a"))
    gl.uniform3fv(u.trait, rvb(trait)); gl.uniform3fv(u.ocre, rvb(ocre)); gl.uniform3fv(u.vide, rvb(vide))
    gl.drawArrays(gl.TRIANGLES, 0, 3)
  }
  const boucle = (t) => {
    image = 0
    if (!boite.isConnected) return
    if (t - avant >= (passages.length ? 15 : 32)) { // 30 images par seconde suffisent à ce mouvement
      const dt = Math.min(0.1, (t - avant) / 1000); avant = t
      if (!immobile()) { v.o += dt; if (pretes === 2) v.ecrit = Math.min(1, v.ecrit + dt / 3.5) }
      dessiner()
    }
    if (vu && !document.hidden && (!immobile() || brille() || bouge)) image = requestAnimationFrame(boucle)
  }
  const relancer = () => { if (!image) image = requestAnimationFrame((t) => { avant = t - 33; boucle(t) }) }

  // Place les mots autour du cercle ; v.ecart les décale le long de l'anneau pendant la rotation
  const etiqueter = () => {
    if (!cadre) return
    const w = boite.clientWidth, n = nav.children.length, etroit = !reduit && !cadran && w < 560, c = Math.cos(v.ecart), s = Math.sin(v.ecart)
    ;[...nav.children].forEach((b, rang) => {
      const i = +b.dataset.place
      let x, y, dx = 0, dy = 0
      if (v.face === "piliers" && !cadran) [x, y] = (reduit ? REDUIT : etroit ? ETROIT : LARGE)[i]
      else if (etroit) [x, y] = ETROIT_FOCUS[Math.round((rang * 8) / n) % 8]
      else { // le mot part de l'anneau et s'étend vers l'extérieur
        const a = -Math.PI / 2 + (2 * Math.PI * rang) / n
        dx = Math.max(-0.5, Math.min(0.5, Math.cos(a))); dy = Math.sin(a) / 2; const r = cadran ? 5.15 : 5.4; x = r * Math.cos(a); y = r * Math.sin(a)
      }
      const gx = cadre.cx + (x * c - y * s) * cadre.unite + dx * b.offsetWidth, gy = cadre.cy + (x * s + y * c) * cadre.unite + dy * b.offsetHeight, m = b.offsetWidth / 2
      b.style.left = `${Math.max(m, Math.min(w - m, gx))}px`; b.style.top = `${gy}px`
    })
  }

  const mot = (place, cle, nom, note, label, agir) => {
    const b = el(agir ? "button" : "div", "vitruve-nom", nav)
    b.dataset.place = place; b.dataset.cle = cle; b.style.setProperty("--rang", place + 1)
    el("span", "plume", b).textContent = nom
    if (note) el("span", "vitruve-score", b).textContent = note
    if (!agir) return b
    b.type = "button"; b.onclick = agir
    if (label) b.setAttribute("aria-label", label)
    b.onpointerenter = b.onfocus = () => { viser(horloge() ? -1 : place) }
    b.onpointerleave = b.onblur = () => viser(-1)
    return b
  }
  const duree = (m) => (m < 1 ? "" : m < 60 ? `${Math.round(m)} min` : `${Math.floor(m / 60)} h ${String(Math.floor(m % 60)).padStart(2, "0")}`)
  const nommer = () => {
    nav.replaceChildren(); viser(-1)
    coeur.textContent = v.face === "focus" ? "Piliers" : cadran ? "Focus" : reduit ? "Accueil" : "Journal"
    boite.classList.toggle("vitruve-focus", v.face === "focus"); boite.classList.toggle("vitruve-horloge", !!horloge())
    nav.setAttribute("aria-label", v.face === "focus" ? "Focus" : "Piliers")
    if (horloge()) {
      mot(0, "TEMPS", v.focus.active.sujet, `${minutes()} min`)
      mot(1, "TERMINER", "Terminer", "", "Terminer le focus", () => v.focaliser("terminer"))
    } else if (v.face === "focus") v.focus.sujets.forEach((x, i) => mot(i, x.cle, x.nom, duree(x.minutes), `Commencer un focus ${x.nom}`, () => v.focaliser(x.cle)))
    else v.secteurs.forEach((x, i) => {
      if (!x.actif) return
      const b = mot(i, x.cle, x.nom, x.score === null ? "" : String(x.score), x.score === null ? `Ouvrir ${x.nom}` : `Ouvrir ${x.nom}, score ${x.score} sur 100`, () => entrer(i, x.cle))
      if (x.cle === v.courant) b.setAttribute("aria-current", "page")
    })
    libellerFocus(); placer()
  }
  const bascule = document.createElement("button")
  bascule.className = "barre-focus"; bascule.type = "button"; boite.before(bascule)
  const libellerFocus = () => {
    bascule.textContent = v.face === "focus" ? "Piliers" : v.focus.active ? `${minutes()} min` : "Focus"
    bascule.setAttribute("aria-label", v.face === "focus" ? "Revenir aux piliers" : v.focus.active ? `Focus en cours, ${minutes()} minutes` : "Focus")
  }

  // Un tour d'anneau : les mots partent le long du cercle, les autres arrivent derrière eux
  const tourner = (changer, sens = 1, face = v.face) => {
    cancelAnimationFrame(rotation)
    if (CALME.matches || !cadre) { rotation = 0; changer(); v.recul = v.face === "focus" ? 1 : 0; nommer(); return }
    const depart = performance.now(), recul = v.recul, vers = face === "focus" ? 1 : 0; let change = false
    nav.inert = true
    const pas = (t) => {
      const p = Math.max(0, Math.min(1, (t - depart) / 1000)), e = p < 0.5 ? 4 * p ** 3 : 1 - (2 - 2 * p) ** 3 / 2
      if (e >= 0.5 && !change) { change = true; changer(); nommer() }
      v.tourne = change && p === 1 ? 0 : (sens * e) % 1
      v.voile = 0.2 + 0.8 * Math.abs(2 * e - 1)
      v.ecart = sens * (e < 0.5 ? e : e - 1) * 2.6
      nav.style.opacity = Math.max(0, Math.abs(2 * e - 1) * 1.6 - 0.6)
      v.recul = recul + (vers - recul) * e
      cadrer(); dessiner()
      if (p < 1) rotation = requestAnimationFrame(pas)
      else { rotation = 0; nav.style.opacity = ""; nav.inert = false; v.tourne = v.ecart = 0; v.voile = 1; relancer() }
    }
    rotation = requestAnimationFrame(pas)
  }
  v.montrer = (face) => { if (face !== v.face) tourner(() => { v.face = face }, face === "focus" ? 1 : -1, face) }
  bascule.onclick = () => {
    const face = v.face === "focus" ? "piliers" : "focus"
    if (reduit && face === "focus") v.deployer()
    else if (!reduit) boite.scrollIntoView({ block: "nearest", behavior: CALME.matches ? "auto" : "smooth" })
    v.montrer(face)
  }
  const minuterie = setInterval(() => {
    if (!v.focus.active) return
    const temps = nav.querySelector("[data-cle=TEMPS] .vitruve-score")
    if (temps) temps.textContent = `${minutes()} min`
    if (cadran) cadrer()
    libellerFocus(); relancer()
  }, 5000)

  // Cadrage : la face « focus » recule un peu pour loger les mots au-dessus et au-dessous (v.recul 0 → 1)
  const cadrer = () => {
    const w = boite.clientWidth, h = boite.clientHeight
    if (!w || !h) return
    const etroit = !reduit && !cadran && w < 560, entre = (a, b) => a + (b - a) * v.recul
    const unite = cadran ? w / 22.5 : reduit ? h / 12.6 : etroit ? Math.min(w / 10.9, h / entre(13.6, 14.8)) : Math.min(w / 15.2, h / entre(12.2, 14.4))
    const cy = cadran ? h / 2 : reduit ? h / 2 + 0.45 * unite : etroit ? h / 2 : h / 2 + entre(0.45, 0) * unite
    cadre = { cx: w / 2, cy, unite, dpr: Math.min(2, devicePixelRatio) }
    boite.style.setProperty("--echelle", reduit || cadran || etroit ? 1 : Math.max(0.7, Math.min(1, unite / 50)).toFixed(3)) // les mots suivent la taille du dessin
    boite.classList.toggle("vitruve-etroit", etroit)
    const px = ([x, y]) => [cadre.cx + x * unite, cadre.cy + y * unite]
    fils.replaceChildren()
    if (v.face === "piliers" && !ops) v.secteurs.forEach((x, i) => {
      if (!x.actif) return
      const a = ((-90 + 72 * i) * Math.PI) / 180, [x1, y1] = px(POINTS[i]), [x2, y2] = px([R * 1.07 * Math.cos(a), R * 1.07 * Math.sin(a)])
      const l = Math.hypot(x2 - x1, y2 - y1), rayon = 0.11 * unite
      svg("line", { x1: x1 + ((x2 - x1) * rayon) / l, y1: y1 + ((y2 - y1) * rayon) / l, x2, y2 }, fils)
      svg("circle", { cx: x1, cy: y1, r: rayon }, fils)
    })
    coeur.style.left = `${cadre.cx}px`; coeur.style.top = `${cadre.cy + (ops ? 1 : 0.2) * unite}px`
    etiqueter()
    if (reduit || cadran) { // trait de lecture ou heure en cours, visible quand le dessin est replié
      const [cx, cy] = px([0, 0])
      v.trait = svg("circle", { class: "vitruve-lecture", cx, cy, r: R * 1.12 * unite, pathLength: 1, transform: `rotate(-90 ${cx} ${cy})` }, fils)
      v.trait.style.strokeDashoffset = 1 - (cadran ? (v.focus.active ? (minutes() % 60) / 60 : 0) : v.lu)
    }
  }
  const placer = () => {
    cadrer()
    if (!cadre) return
    const l = Math.round(boite.clientWidth * cadre.dpr), h = Math.round(boite.clientHeight * cadre.dpr)
    if (toile.width !== l || toile.height !== h) { toile.width = l; toile.height = h }
    dessiner() // changer la taille d'une toile l'efface : on redessine avant l'affichage, sinon elle clignote
    relancer()
  }

  // On entre dans le dessin par le membre choisi, puis la page s'ouvre
  const entrer = (i, cle) => {
    if (immobile() || !cadre) return v.ouvrir(cle)
    const x = cadre.cx + point(i)[0] * cadre.unite, y = cadre.cy + point(i)[1] * cadre.unite
    boite.style.transformOrigin = `${x}px ${y}px`
    const a = boite.animate([{ transform: "scale(1)", opacity: 1 }, { transform: "scale(1.5)", opacity: 0 }], { duration: 380, easing: "cubic-bezier(.4, 0, .8, .4)", fill: "forwards" })
    a.onfinish = () => { v.ouvrir(cle); setTimeout(() => a.cancel(), 4000) } // réapparaît si la page ne s'ouvre pas
  }

  v.maj = (data, ouvrir, focaliser) => {
    v.ouvrir = ouvrir; v.focaliser = focaliser
    const { secteurs, focus, courant } = data, avant = v.focus.active, nouveau = JSON.stringify([secteurs, focus, courant, data.variante])
    if (reduit && courant !== v.courant) { if (v.courant) { v.defile.scrollTop = 0; v.face = "piliers"; v.recul = 0 } v.courant = courant; v.replier() }
    if (focus.active) v.debut = Date.now() - focus.active.ecoule * 60000
    if (nouveau === v.recu) return
    v.recu = nouveau
    const poser = () => { v.secteurs = secteurs; v.focus = focus }
    // Début ou fin de session : l'anneau tourne vers l'horloge, ou revient aux piliers
    if (v.face === "focus" && !avant !== !focus.active) tourner(() => { poser(); if (!focus.active) { v.face = "piliers"; v.replier?.() } }, focus.active ? 1 : -1, focus.active ? "focus" : "piliers")
    else { poser(); nommer() }
  }
  if (reduit) {
    // Défilement : le dessin se replie en médaillon (repli 0 → 1), un clic le redéploie par-dessus la page.
    const app = boite.closest(".stApp"), defile = (v.defile = boite.closest("[data-testid='stMain']"))
    const retour = el("button", "vitruve-retour", boite), fond = el("div", "vitruve-fond", boite)
    boite.prepend(fond); nav.before(retour); retour.type = "button"
    let repli = 0, deploye = false, depuis = 0, quand = 0, suivi = 0
    const cible = () => (deploye ? 0 : Math.min(1, defile.scrollTop / 160))
    const poser = () => {
      const ferme = repli > 0.5
      app.style.setProperty("--defile", Math.min(1, defile.scrollTop / 160))
      boite.style.setProperty("--repli", repli)
      boite.style.setProperty("--fond", deploye ? 1 - repli : 0)
      if (!v.voile || v.voile === 1) nav.inert = ferme
      retour.setAttribute("aria-label", ferme ? "Déployer le dessin" : "Revenir à l'accueil")
      retour.setAttribute("aria-expanded", String(!ferme))
    }
    const suivre = () => {
      suivi = 0
      const ecart = cible() - repli
      repli = CALME.matches || Math.abs(ecart) < 0.004 ? cible() : repli + ecart * 0.2
      poser()
      if (repli !== cible()) suivi = requestAnimationFrame(suivre)
    }
    const bouger = () => { if (!suivi) suivi = requestAnimationFrame(suivre) }
    const lire = () => {
      const reste = defile.scrollHeight - defile.clientHeight
      v.lu = reste > 4 ? Math.min(1, defile.scrollTop / reste) : 0
      if (v.trait) v.trait.style.strokeDashoffset = 1 - v.lu
      if (deploye && Math.abs(defile.scrollTop - depuis) > 60) { deploye = false; v.montrer("piliers") }
      bouger(); relancer()
    }
    v.replier = () => { deploye = false; lire() }
    v.deployer = () => { deploye = true; depuis = defile.scrollTop; quand = performance.now(); bouger() }
    const ranger = () => { v.replier(); v.montrer("piliers") }
    retour.onclick = (e) => {
      if (repli > 0.5) v.deployer()
      else if (e.detail && performance.now() - quand > 500) v.toucher(e) // souris : la partie du dessin visée
      else if (performance.now() - quand > 500) v.ouvrir("HUB") // un double-clic déploie sans quitter la page
    }
    const dehors = (e) => { if (deploye && !boite.contains(e.target) && e.target !== bascule) ranger() }
    const echap = (e) => { if (deploye && e.key === "Escape") { ranger(); retour.focus({ preventScroll: true }) } }
    const contenu = new ResizeObserver(lire)
    contenu.observe(defile.firstElementChild)
    defile.addEventListener("scroll", lire, { passive: true }); document.addEventListener("pointerdown", dehors); document.addEventListener("keydown", echap)
    v.finRepli = () => {
      cancelAnimationFrame(suivi); contenu.disconnect(); app.style.removeProperty("--defile")
      defile.removeEventListener("scroll", lire); document.removeEventListener("pointerdown", dehors); document.removeEventListener("keydown", echap)
    }
    poser()
  }

  // Le cadran de bureau s'ouvre par une adresse dynastasie: enregistrée par `scripts/cadran.py --installer`
  if (!reduit && !cadran && /Linux x86|Linux aarch/.test(navigator.platform) && matchMedia("(hover: hover)").matches) {
    const detacher = el("a", "vitruve-detacher", boite)
    detacher.href = "dynastasie:cadran"; detacher.textContent = "Détacher"
  }

  const libeller = () => { pause.textContent = v.arret ? "Animer" : "Pause"; pause.hidden = reduit || cadran || CALME.matches }
  pause.onclick = () => { v.arret = !v.arret; localStorage.setItem("vitruve-pause", v.arret ? "1" : "0"); libeller(); relancer() }
  libeller()

  if (gl && !ops) ["vitruve", "ecriture"].forEach((nom, i) => {
    const img = new Image()
    img.onload = () => {
      gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, gl.createTexture())
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true)
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img)
      for (const c of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, c, gl.CLAMP_TO_EDGE)
      gl.generateMipmap(gl.TEXTURE_2D); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR)
      const fin = gl.getExtension("EXT_texture_filter_anisotropic")
      if (fin) gl.texParameteri(gl.TEXTURE_2D, fin.TEXTURE_MAX_ANISOTROPY_EXT, 8)
      pretes++; relancer()
    }
    img.src = `${images}${nom}.png`
  })
  const taille = new ResizeObserver(placer), visible = new IntersectionObserver(([e]) => { vu = e.isIntersecting; if (vu) relancer() })
  taille.observe(boite); visible.observe(boite)
  const reprise = () => relancer(), calme = () => { libeller(); relancer() }
  const theme = new MutationObserver(reprise) // changement clair / sombre pendant une pause
  theme.observe(document.head, { childList: true, subtree: true }); document.addEventListener("visibilitychange", reprise); CALME.addEventListener("change", calme)
  document.fonts.ready.then(placer)
  v.fin = () => {
    v.finRepli?.(); clearInterval(minuterie); cancelAnimationFrame(rotation); bascule.remove()
    cancelAnimationFrame(image); taille.disconnect(); visible.disconnect(); theme.disconnect()
    document.removeEventListener("visibilitychange", reprise); CALME.removeEventListener("change", calme)
    gl?.getExtension("WEBGL_lose_context")?.loseContext()
    boite.remove(); delete parent.vitruve
  }
  return v
}

// Titres et mots à la plume : la lumière suit la souris (custom.css, --lueur)
const ECRITS = ".stApp :is(h2, h3, h4, .plume, .st-key-barre a p)"
if (!window.lueurEcrits) {
  window.lueurEcrits = true
  document.addEventListener("pointermove", (e) => {
    const n = e.target.closest?.(ECRITS)
    if (!n) return
    const c = n.getBoundingClientRect()
    n.style.setProperty("--sx", `${e.clientX - c.left}px`); n.style.setProperty("--sy", `${e.clientY - c.top}px`)
  }, { passive: true })
}

export default function ({ parentElement, data, setTriggerValue }) {
  const ops = data.habillage === "ops"
  if (parentElement.vitruve && parentElement.vitruve.ops !== ops) parentElement.vitruve.fin()
  const v = (parentElement.vitruve ??= creer(parentElement, data.reduit, data.cadran, data.images ?? "/app/static/oeuvres/", ops))
  v.maj(data, (cle) => setTriggerValue("ouvrir", cle), (cle) => setTriggerValue("focus", cle))
  return () => v.fin()
}
