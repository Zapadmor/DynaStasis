"""Coach d'entraînement : mesures, forme, phases, charge prévue et validation d'un plan.

Fonctions pures (ni base, ni réseau, ni sous-processus) : l'orchestration est dans `src/services/coach.py`.
Le modèle de langage ne calcule rien ; il compose des séances que `validator.py` accepte ou refuse.
"""
