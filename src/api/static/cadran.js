// Cadran de bureau : le dessin de l'application dans une fenêtre ronde (scripts/cadran.py).
// Replié : un médaillon. Un clic le déploie sur le focus ; un clic sur la figure tourne vers les piliers.
import "./habillage/ops.js"
import dessiner from "./habillage/vitruve.js"

const $ = (id) => document.getElementById(id)
const { jeton = "" } = window.CADRAN ?? {}
const dire = (message) => window.webkit?.messageHandlers?.cadran?.postMessage(JSON.stringify(message))
const CALME = matchMedia("(prefers-reduced-motion: reduce)")
let repli = 1, deploye = false, image = 0, depart = 0, recu = null

const poser = () => {
  $("cadran").style.setProperty("--repli", repli)
  document.body.classList.toggle("replie", repli > 0.5)
  document.body.classList.toggle("deploye", deploye)
  $("figure").setAttribute("aria-label", deploye ? "Tourner le cadran" : "Déployer le cadran")
}
const bouger = () => {
  const cible = deploye ? 0 : 1, ecart = cible - repli
  repli = CALME.matches || Math.abs(ecart) < 0.004 ? cible : repli + ecart * 0.2
  poser()
  image = repli === cible ? 0 : requestAnimationFrame(bouger)
  if (!image && !deploye) { dire({ ouvert: false }); $("dessin").vitruve?.montrer("piliers") }
}
const ouvrir = (etat) => {
  clearTimeout(depart)
  if (etat === deploye) return
  deploye = etat
  if (etat) { dire({ ouvert: true }); $("dessin").vitruve?.montrer("focus"); lire() }
  if (!image) image = requestAnimationFrame(bouger)
}

let voyage = false
const montrer = async (donnees) => {
  if (voyage) return
  // Le thème suit celui de l'application : le dessin tourne vers l'avant (Ops) ou à rebours, et change à mi-tour
  const change = recu && recu.habillage !== donnees.habillage, sens = donnees.habillage === "ops" ? 1 : -1
  const tourner = (a, b, easing) => $("cadran").querySelectorAll("#disque, #dessin").forEach((n) => n.animate([{ rotate: `${a * sens}deg`, opacity: a ? 0 : 1 }, { rotate: `${b * sens}deg`, opacity: b ? 0 : 1 }], { duration: 420, easing, fill: b ? "forwards" : "none" }))
  if (change && !CALME.matches) { voyage = true; tourner(0, 200, "ease-in"); await new Promise((f) => setTimeout(f, 420)); voyage = false }
  recu = donnees
  document.documentElement.classList.toggle("ops", donnees.habillage === "ops")
  document.documentElement.classList.toggle("sombre", donnees.variante === "sombre")
  const { active } = donnees.focus
  $("temps").textContent = active ? `${active.ecoule} min` : ""
  dessiner({
    parentElement: $("dessin"),
    data: { ...donnees, cadran: true, reduit: false, courant: null, images: "habillage/oeuvres/" },
    setTriggerValue: (nom, cle) => (nom === "ouvrir" ? (dire({ page: cle }), ouvrir(false)) : agir(cle)),
  })
  if (change) {
    if (deploye) $("dessin").vitruve.montrer("focus")
    $("cadran").querySelectorAll("#disque, #dessin").forEach((n) => n.getAnimations().forEach((a) => a.cancel()))
    if (!CALME.matches) tourner(-200, 0, "ease-out")
  }
}
const appeler = async (chemin, corps) => {
  const r = await fetch(chemin, { method: corps ? "POST" : "GET", headers: { Authorization: `Bearer ${jeton}`, "Content-Type": "application/json" }, body: corps && JSON.stringify(corps) })
  if (!r.ok) throw new Error(r.status === 401 || r.status === 503 ? "Jeton de l'API refusé" : `Erreur ${r.status}`)
  return r.json()
}
const avertir = (texte) => { $("avis").textContent = texte; setTimeout(() => { $("avis").textContent = "" }, 5000) }
const lire = async () => {
  try { montrer(await appeler("api/cadran")) } catch (e) { if (!recu) $("temps").textContent = "hors ligne"; if (deploye) avertir(e instanceof TypeError ? "DynaStasie ne répond pas" : e.message) }
}
const agir = async (choix) => {
  try {
    const { refus, ...donnees } = await appeler("api/cadran/focus", { choix })
    if (refus) avertir(refus)
    montrer(donnees)
  } catch (e) { avertir(e instanceof TypeError ? "DynaStasie ne répond pas" : e.message) }
}

$("figure").onclick = (e) => {
  const v = $("dessin").vitruve
  if (!deploye) ouvrir(true)
  else if (e.detail) v?.toucher(e) // une aile ou un secteur, ou le cœur qui tourne le cadran
  else v?.montrer(v.face === "focus" ? "piliers" : "focus")
}
// Appelé par la fenêtre : la souris entre dans le disque ou le quitte
window.survoler = (dedans) => { clearTimeout(depart); if (!dedans) depart = setTimeout(() => ouvrir(false), 900) }
$("fermer").onclick = () => dire({ fermer: true })
document.addEventListener("keydown", (e) => { if (e.key === "Escape") ouvrir(false) })
document.addEventListener("contextmenu", (e) => e.preventDefault())
// Appelé par la fenêtre : coin de l'écran (-1 ou 1 sur chaque axe)
window.ancrer = (x, y) => { $("cadran").style.setProperty("--cx", x); $("cadran").style.setProperty("--cy", y) }
if (window.CADRAN) { ancrer(window.CADRAN.x, window.CADRAN.y) }
poser(); lire(); setInterval(lire, 5000)
