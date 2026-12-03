-- Exercice masqué : gardé en bibliothèque (historique, calculs) mais absent des listes de choix de la
-- PWA et de la saisie Streamlit. Sert aux exercices anciens qu'on ne fait plus, sans casser les séances
-- qui les référencent (supprimer une ligne d'exercice laisse des séances orphelines).
ALTER TABLE exercise_library ADD COLUMN masque INTEGER NOT NULL DEFAULT 0;
