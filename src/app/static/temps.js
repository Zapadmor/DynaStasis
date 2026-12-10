// Changement d'habillage : un tunnel de cadrans. Vers « Ops » les années avancent depuis 1490, vers « Manuscrit » elles remontent.
// Le tunnel couvre l'écran pendant que le serveur refait la page, puis s'ouvre quand elle est prête.
const ANNEES = { manuscrit: 1490, ops: new Date().getFullYear() }
const EPOQUES = { // fond, trait, accent
  manuscrit: { clair: ["#f1e6cc", "#3a1f0d", "#8a5a12"], sombre: ["#14110d", "#efe6d3", "#d9bb85"] },
  ops: { clair: ["#f7f3ea", "#1a1815", "#82641f"], sombre: ["#0b0b0c", "#f5f2ea", "#c6a664"] },
}
const COUVRIR = 480, TRAVERSER = 1500, OUVRIR = 650, ATTENTE = 8000
const doux = (x) => { const p = Math.max(0, Math.min(1, x)); return p * p * (3 - 2 * p) }
const meler = (a, b, p) => `rgb(${[1, 3, 5].map((i) => Math.round(parseInt(a.slice(i, i + 2), 16) * (1 - p) + parseInt(b.slice(i, i + 2), 16) * p)).join(" ")})`

/** Joue la traversée vers l'habillage `vers`. `changer` part écran couvert ; `pret` dit si la page est refaite. */
function voyager(vers, sombre, changer, pret) {
  if (document.querySelector(".voyage")) return
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return changer()
  const de = vers === "ops" ? "manuscrit" : "ops", sens = vers === "ops" ? 1 : -1, ton = sombre ? "sombre" : "clair"
  const avant = EPOQUES[de][ton], apres = EPOQUES[vers][ton]
  const toile = document.createElement("canvas"), c = toile.getContext("2d")
  toile.className = "voyage"; toile.setAttribute("aria-hidden", "true")
  toile.style.cssText = "position:fixed;inset:0;width:100%;height:100%;z-index:2147483647"
  document.body.append(toile)
  const dessin = document.querySelector(".vitruve:not(.vitruve-reduit) canvas")?.getBoundingClientRect()
  const debut = performance.now()
  let change = false, ouverture = 0, presse = false, annee = 0, course = 0, dernier = debut
  const presser = (e) => { if (e.type === "pointerdown" || e.key === "Escape") presse = true }
  toile.addEventListener("pointerdown", presser); document.addEventListener("keydown", presser)

  const image = (t) => {
    const dpr = Math.min(2, devicePixelRatio), w = innerWidth, h = innerHeight, e = Math.max(0, t - debut), dt = Math.min(50, Math.max(0, t - dernier)) / 1000
    dernier = t
    if (toile.width !== Math.round(w * dpr) || toile.height !== Math.round(h * dpr)) { toile.width = Math.round(w * dpr); toile.height = Math.round(h * dpr) }
    const x = dessin ? Math.min(w, dessin.left + dessin.width / 2) : w / 2, y = dessin ? Math.min(h * 0.6, dessin.top + dessin.height / 2) : h / 2, portee = Math.hypot(Math.max(x, w - x), Math.max(y, h - y))
    if (!change && e >= COUVRIR + 40) { change = true; changer() }
    if (!ouverture && change && ((e > COUVRIR + (presse ? 0 : TRAVERSER) && pret()) || e > ATTENTE)) ouverture = t
    const o = ouverture ? (t - ouverture) / OUVRIR : 0
    if (o >= 1) { toile.remove(); document.removeEventListener("keydown", presser); return }
    // L'année ralentit près du but et ne l'atteint que lorsque la page est prête
    const but = ouverture ? 1 : 0.985 * doux(e / (COUVRIR + TRAVERSER))
    annee = Math.max(annee, ouverture ? annee + (1 - annee) * Math.min(1, dt * 14) : but)
    course += dt * (0.5 + 3.2 * Math.sin(Math.PI * Math.min(0.85, e / (COUVRIR + TRAVERSER)))) // vitesse du tunnel
    const p = doux((annee - 0.25) / 0.5), [fond, trait, accent] = [0, 1, 2].map((i) => meler(avant[i], apres[i], p))

    c.setTransform(dpr, 0, 0, dpr, 0, 0); c.globalCompositeOperation = "source-over"; c.globalAlpha = 1; c.clearRect(0, 0, w, h)
    c.save(); c.beginPath(); c.arc(x, y, portee * doux(e / COUVRIR) + 1, 0, 7); c.clip()
    c.fillStyle = fond; c.fillRect(0, 0, w, h); c.translate(x, y)
    const avance = sens * course, base = Math.floor(avance)
    for (let k = 0; k < 11; k++) {
      const rang = k - (((avance % 1) + 1) % 1) * -1, r = 46 * Math.exp(rang * 0.36), n = k - base // n : identité de l'anneau, stable quand il avance
      if (r > portee * 1.2) continue
      const dore = ((n % 3) + 3) % 3 === 0, tour = avance * (n % 2 ? 0.55 : -0.35) + n, gradues = r < 130 ? 12 : 60
      c.globalAlpha = Math.min(1, rang / 2) * 0.75; c.strokeStyle = dore ? accent : trait; c.lineWidth = Math.max(0.6, r / 260)
      c.beginPath(); c.arc(0, 0, r, 0, 7); c.stroke()
      c.beginPath()
      for (let g = 0; g < gradues; g++) { const a = tour + (g / gradues) * 2 * Math.PI, l = r * (g % 5 ? 0.975 : 0.94); c.moveTo(l * Math.cos(a), l * Math.sin(a)); c.lineTo(r * Math.cos(a), r * Math.sin(a)) }
      c.stroke()
      if (dore) { c.lineWidth *= 2.5; c.beginPath(); c.arc(0, 0, r * 1.03, tour * 2, tour * 2 + 1.6); c.stroke() }
    }
    // Au centre : l'année et l'aiguille, dans le sens du voyage
    const an = Math.round(ANNEES[de] + (ANNEES[vers] - ANNEES[de]) * annee)
    c.globalAlpha = 1; c.fillStyle = fond; c.beginPath(); c.arc(0, 0, 84, 0, 7); c.fill()
    c.strokeStyle = accent; c.lineWidth = 2; c.beginPath(); c.arc(0, 0, 84, -Math.PI / 2, -Math.PI / 2 + sens * 2 * Math.PI * Math.max(0.001, annee), sens < 0); c.stroke()
    c.fillStyle = trait; c.font = "500 52px Fell, Georgia, serif"; c.textAlign = "center"; c.textBaseline = "middle"; c.fillText(String(an), 0, 2)
    c.restore()
    if (o > 0) { // la nouvelle page apparaît par le centre
      const r = portee * 1.15 * doux(o), g = c.createRadialGradient(x, y, r * 0.86, x, y, r + 1)
      g.addColorStop(0, "#000"); g.addColorStop(1, "#0000")
      c.globalCompositeOperation = "destination-out"; c.fillStyle = g; c.beginPath(); c.arc(x, y, r + 1, 0, 7); c.fill()
    }
    requestAnimationFrame(image)
  }
  requestAnimationFrame(image)
}
