-- Équipement d'un exercice à charge pour une séance : 'barbell' (barre) ou 'dumbbell' (altères).
-- NULL = non précisé. Le poids saisi reste la charge totale.
ALTER TABLE workout_session_exercises ADD COLUMN equipment TEXT;

-- Fusion « Wrist curl (barbell) » + « Wrist curl (dumbell) » en un seul « Wrist curl » : l'équipement
-- passe de l'ancien nom à la colonne equipment des séances déjà enregistrées. Sans effet si l'un des
-- deux exercices manque (base neuve ou déjà migrée).
UPDATE workout_session_exercises SET equipment = 'barbell'
 WHERE exercise_id = (SELECT id FROM exercise_library WHERE name = 'Wrist curl (barbell)')
   AND EXISTS (SELECT 1 FROM exercise_library WHERE name = 'Wrist curl (dumbell)');
UPDATE workout_session_exercises SET equipment = 'dumbbell'
 WHERE exercise_id = (SELECT id FROM exercise_library WHERE name = 'Wrist curl (dumbell)')
   AND EXISTS (SELECT 1 FROM exercise_library WHERE name = 'Wrist curl (barbell)');
UPDATE workout_session_exercises
   SET exercise_id = (SELECT id FROM exercise_library WHERE name = 'Wrist curl (barbell)')
 WHERE exercise_id = (SELECT id FROM exercise_library WHERE name = 'Wrist curl (dumbell)')
   AND EXISTS (SELECT 1 FROM exercise_library WHERE name = 'Wrist curl (barbell)');
UPDATE workout_template_exercises
   SET exercise_id = (SELECT id FROM exercise_library WHERE name = 'Wrist curl (barbell)')
 WHERE exercise_id = (SELECT id FROM exercise_library WHERE name = 'Wrist curl (dumbell)')
   AND EXISTS (SELECT 1 FROM exercise_library WHERE name = 'Wrist curl (barbell)');
DELETE FROM exercise_library
 WHERE name = 'Wrist curl (dumbell)'
   AND EXISTS (SELECT 1 FROM exercise_library WHERE name = 'Wrist curl (barbell)');
UPDATE exercise_library SET name = 'Wrist curl'
 WHERE name = 'Wrist curl (barbell)'
   AND NOT EXISTS (SELECT 1 FROM exercise_library WHERE name = 'Wrist curl');

-- « Curl hold (dumbell) » : statique, donc sans choix d'équipement. On retire l'équipement du nom.
UPDATE exercise_library SET name = 'Curl hold'
 WHERE name = 'Curl hold (dumbell)'
   AND NOT EXISTS (SELECT 1 FROM exercise_library WHERE name = 'Curl hold');
