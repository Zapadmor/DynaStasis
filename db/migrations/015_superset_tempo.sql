-- Superset : numéro de groupe commun aux exercices enchaînés (NULL = exercice isolé).
ALTER TABLE workout_session_exercises ADD COLUMN superset_group INTEGER;
-- Tempo d'une série, 4 chiffres (excentrique, bas, concentrique, haut), ex. '3010'.
-- NULL = tempo par défaut 1010.
ALTER TABLE workout_session_sets ADD COLUMN tempo TEXT;
