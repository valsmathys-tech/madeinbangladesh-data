# Made in Bangladesh — données et veille

Le robot de Made in Bangladesh. Chaque matin, il :

1. **relève les chiffres** (inflation, importations de l'UE, accès au marché européen, usines, salaire minimum) auprès de plusieurs sources ;
2. **les croise** : un chiffre n'est « recoupé » que si deux sources indépendantes concordent, sinon il est publié « à confirmer », avec la raison ;
3. **les reformule** en trois niveaux (mots-clés, phrase claire, détail sourcé), en français et en anglais ;
4. **lit la presse chaque jour** et met de côté les articles sur le textile ; le **lundi**, il regroupe ceux de la semaine par fait et rédige la sélection « Derrière l'étiquette » : sujets recoupés par deux médias indépendants, puis quelques sujets importants à un seul média, publiés « à confirmer » ;
5. **t'envoie la sélection à relire** (demande de validation GitHub, avec notification par e-mail) ; tu le publies d'un clic ;
6. **met le site à jour**.

## Chaque semaine

- **Publier la sélection** : ouvre la demande « Sélection du … à relire », puis *Merge pull request* → *Confirm*.
- **Corriger** : *Files changed* → *…* → *Edit file* sur `data/briefs/…json`, puis publie.
- **Ne pas publier** : *Close pull request*. Sans réponse, elle se ferme seule après 3 jours.
- **Lancer le robot à la main** : onglet *Actions* → *Veille quotidienne et sélection de la semaine* → *Run workflow* (case « Rédiger la sélection maintenant » pour ne pas attendre le lundi).

## Ce que tu peux modifier sans coder

| Fichier | Ce qu'il contient |
|---|---|
| `config/site.json` | Nom de la veille, phrase d'accroche, police Adobe Fonts (`adobe_fonts_kit`), nombre de sujets par sélection (`max_brief_items`), dont sujets à un seul média (`max_single_source_items`), jour de la sélection (`brief_weekday`) |
| `config/rules.json` | Règles de la charte : mots interdits, noms à ne pas citer, style, seuil d'alerte |
| `config/feeds.json` | Médias lus chaque matin et mots-clés du textile |
| `config/indicators.json` | Les indicateurs et leurs sources |
| `data/facts.json` | Faits relevés à la main (salaire minimum, sortie de la catégorie des pays les moins avancés), avec leurs sources |
| `data/manual.json` | Chiffres lus dans des PDF (ex. Export Promotion Bureau) |
| `data/series/` | Le registre des séries Made in Bangladesh |

Après une modification, le site se republie seul.

## Réglages du dépôt

- **Secrets** (*Settings → Secrets and variables → Actions*) : `MISTRAL_API_KEY` (ou `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`), et plus tard `OSHUB_API_TOKEN` (Open Supply Hub).
- **Variable** `AUTO_PUBLISH` = `true` : la sélection est publiée sans relecture. À n'activer qu'après quelques mois de relecture.
- **Pages** : source *GitHub Actions*.

## Traçabilité

- `data/logs/` : chaque requête (adresse, date, empreinte de la réponse) et chaque appel d'IA (modèle, volume).
- `data/history/` : chaque changement de valeur ou de statut, daté.
- L'historique Git garde toutes les versions de tous les fichiers.

## Garde-fous de l'IA

L'IA reformule et traduit, elle n'invente rien. Chaque texte est vérifié avant d'être gardé : tout nombre absent des sources, tout mot interdit par la charte ou tout nom à ne pas citer fait refuser le texte, qui est remplacé par un texte type. Sans clé d'IA, le robot fonctionne quand même, avec des textes types.

## Pour les développeurs

Python 3.12, bibliothèque standard uniquement. `python scripts/run.py daily` ; tests : `python -m unittest discover -s tests`.
