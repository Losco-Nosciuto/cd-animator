# Creature Browser — batch animation import

Batch importing is inside **From the game → Creature Browser**.

1. Import the creature skeleton or character with the normal game import
   button, or use **Import character** in Creature Browser.
2. To import animations onto an already-built armature, select it in the
   viewport and choose the matching record in Creature Browser.
3. Pick the CharacterInfo record and filter its animations:
   - **Referenced**: track-compatible clips from the action package, including
     inherited charts/blends, marked Direct or Inherited.
   - **Folder candidates**: other clips in the motion folder, not validated.
4. Check rows individually, drag across checkboxes, or use **Select all**,
   **Deselect all**, **Select All Direct**, **Select All Inherited**,
   **Invert Selection**. Bulk actions apply to the current filtered list and
   clear checks hidden by previous filters.
5. Press **Import N selected** (or **Import first animation** when no row is
   checked). Already-imported clips on the same rig are skipped by full source
   path; actions use Fake User and the last successful one is previewed through
   the normal CD Animator setup when applicable. **Import character** opens the
   character options without the character/animation lists and uses the same
   checked/first clip selection.

The Text Editor report **CD Animator Batch Report** lists every OK, SKIP and
FAILED clip. Referenced rows are validated against the rig before listing;
folder candidates are unverified. The add-on source contains no game assets.
