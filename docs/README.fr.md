<h1 align="center">Outil de mesure automatique de l'atlas de Paxinos</h1>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="python">
  <img src="https://img.shields.io/badge/segmentation-OpenCV-5C3EE8?logo=opencv&logoColor=white" alt="OpenCV">
  <img src="https://img.shields.io/badge/output-PNG%20%7C%20JSON-brightgreen" alt="output">
  <a href="https://github.com/ursa-minor-alkaid/Auto-Paxinos/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-MITNC--1.0-red.svg" alt="License: MITNC-1.0"></a>
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <b>Français</b>
</p>

Lit automatiquement les coordonnées stéréotaxiques d'un noyau (origine au bregma) à partir du PDF schématique de *Paxinos and Franklin's The Mouse Brain in Stereotaxic Coordinates (5e édition)*, puis écrit une image annotée avec grille millimétrique et un fichier JSON.

---

## Système de coordonnées

La préface de l'atlas (page xi) définit la signification des échelles imprimées sur les quatre bords de la page :

| Position                    | Signification                                                       | Sens positif         |
| --------------------------- | ------------------------------------------------------------------- | -------------------- |
| Chiffres noirs 0–5, à gauche | Distance dorso-ventrale au plan horizontal de la ligne interauriculaire | Vers le haut (dorsal) |
| Chiffres rouges 1–6, à droite | Distance dorso-ventrale au plan crânien bregma–lambda              | Vers le bas (ventral) |
| Chiffres, bords supérieur et inférieur | Distance à la ligne médiane (ML, médio-latérale)          | Ligne médiane = 0    |
| Grand chiffre, en bas à gauche | Distance antéro-postérieure au plan vertical interauriculaire (Interaural) |              |
| Chiffre rouge, en haut à droite | Distance antéro-postérieure au plan vertical du bregma (Bregma)  | Vers l'avant         |

La plus petite graduation est de 0,25 mm et un chiffre est imprimé tous les 1 mm. Les coordonnées d'injection s'écrivent généralement `x(ML) = ±… mm, y(AP) = valeur bregma, z(DV) = profondeur depuis le plan bregma–lambda`.

---

## Principe

### Calibration de la page (atlas_core.calibrate)

Le PDF schématique est un fichier vectoriel : le texte possède une couche texte et les traits une couche de tracés, ce qui permet de retrouver avec précision la relation linéaire entre les points PDF et les millimètres de l'atlas :

1. `get_text('dict')` fournit tous les fragments de texte avec leur cadre et leur corps de police ; trois groupes de chiffres de l'échelle (bord supérieur, bord gauche, bord droit) sont sélectionnés par position. La valeur des chiffres est la valeur en millimètres.
2. Chaque groupe est ajusté par moindres carrés selon `coordonnée = origine + points par mm × valeur en mm`. La médiane des trois pentes sert d'échelle (environ 69,08 pt/mm pour cet atlas).
3. `get_drawings()` récupère les petits traits de graduation des quatre marges, ce qui permet de déduire que la graduation minimale est de 0,25 mm et d'obtenir la grille de graduation.
4. Le centre du cadre des chiffres présente un décalage systématique d'environ 1 pt par rapport aux traits, dû à la métrique de la police, et les traits des glyphes peuvent être pris pour des graduations. La phase de la grille est donc déterminée en deux étapes : une tolérance stricte (0,35 pt) élimine d'abord les fausses graduations de type trait de glyphe, puis, parmi les phases candidates, on retient celle qui minimise la distance moyenne entre les centres des chiffres et le point de grille le plus proche.
5. L'origine est l'ordonnée à l'origine de l'ajustement, ramenée au point de grille le plus proche.

Après calibration, on obtient trois origines (ligne médiane `X0`, origine bregma `YR0`, origine interauriculaire `YB0`) et l'échelle `MM`.

### Extrêmes du contour (atlas_core.outline_extremes)

La page est rendue en bitmap, puis les pixels de la couleur du contour de coupe (bleu foncé, RGB≈(16,103,153), détectée automatiquement à partir de la couleur du tracé vectoriel) sont sélectionnés. Le point le plus haut et le point le plus bas sont mesurés et convertis dans les deux systèmes DV. Cela répond à des questions telles que la position du sommet du cerveau et la raison pour laquelle 0 ne se trouve pas au bas du cerveau, et sert aussi à calculer la profondeur d'injection depuis la surface du cerveau.

### Segmentation de la région du noyau (atlas_nucleus.measure)

1. **Localiser l'étiquette** : rechercher dans la couche texte le fragment identique à l'abréviation (en excluant la liste d'abréviations en petits caractères en bas de page), prendre le centre de l'étiquette, puis la répartir en une occurrence gauche et une occurrence droite de part et d'autre de la ligne médiane.
2. **Rendre une fenêtre** : prendre un rectangle centré sur l'étiquette, de rayon `--window` (0,8 mm par défaut), et le rendre en bitmap à `--dpi` (900 par défaut).
3. **Construire les barrières** : l'intérieur du noyau est blanc et la frontière est un trait plein ou pointillé. Les pixels non blancs servent de barrières. Les pointillés comportent des lacunes (1,44 pt pour cet atlas) que l'on ferme par dilatation morphologique. Le rayon de dilatation vaut `lacune / 2 + 4` pixels, ce qui garantit 2K supérieur à la largeur de la lacune.
4. **Étiquetage des composantes connexes** : l'espace blanc restant est analysé par `connectedComponentsWithStats`, avec un filtrage par aire (`--min-area` à `--max-area`) pour obtenir les candidats.
5. **Sélection de la cible** : on retient le candidat présent au voisinage de l'étiquette (rayon 0,2 mm) dont le barycentre est le plus proche de celle-ci. Cette étape exploite la convention selon laquelle les étiquettes de l'atlas sont imprimées à l'intérieur du noyau ou juste à côté. Si aucune région de taille adaptée n'apparaît près de l'étiquette, le programme se rabat sur le barycentre le plus proche et émet un avertissement.
6. **Conversion et sortie** : le rectangle englobant et le barycentre sont convertis des pixels en millimètres, ce qui donne `plage ML / plage DV / aire / barycentre`, puis combinés en coordonnées d'origine bregma `x(ML), y(AP), z(DV)`. La hauteur de la surface cérébrale à cette ML est également fournie, d'où la profondeur depuis la surface du cerveau.

### Fusion de régions (atlas_nucleus.measure_merged)

Lorsque la fusion de régions est activée (`--merge` en ligne de commande) et que plusieurs abréviations sont fournies, chaque membre est d'abord segmenté, puis, de chaque côté, les masques des membres sont placés sur une même grille de pixels et réunis par union. L'union fournit la plage, l'aire de l'union et le barycentre commun ; l'aire propre de chaque membre ainsi que la somme des aires des membres sont également indiquées. Les chevauchements entre membres ne sont pas comptés deux fois dans l'aire de l'union. `--merge` exige au moins deux abréviations ; plusieurs abréviations sans `--merge` déclenchent une erreur.

### Recherche de pages par abréviation (atlas_search.search_pdf)

Recherche l'abréviation dans la couche texte de toutes les pages du PDF de l'atlas et renvoie le numéro de page, le numéro de figure, les valeurs Bregma / Interaural et la liste des étiquettes. L'interface s'en sert pour rendre chaque page trouvée en entier dans le volet « résultats de recherche », étiquettes encadrées. Ne sont conservées que les pages de figures dont `page_ap` parvient à lire le bregma ; si ce filtrage ne donne aucun résultat alors que des correspondances textuelles brutes existent, la recherche se rabat sur une correspondance non filtrée (résultats signalés comme pages non standard). Les résultats sont groupés dans l'ordre des abréviations fournies et triés par numéro de page à l'intérieur de chaque groupe.

---

## Utilisation

```bash
python paxinos_auto.py calibrate --page 43                    # calibration seule : origines et résidus
python paxinos_auto.py outline   --page 43                    # extrêmes du contour
python paxinos_auto.py nucleus   --page 43 --abbr AD          # mesure du noyau, image et JSON
python paxinos_auto.py nucleus   --page 43 --abbr AD AVDM --merge    # fusion de régions
python paxinos_auto.py all       --page 43 --abbr AD --list   # calibration + contour + noyau, liste des candidats
python paxinos_auto.py find      --abbr AD                    # recherche l'abréviation dans tout le PDF
python paxinos_auto.py find      --abbr AD AVDM --json out/found.json   # plusieurs abréviations, export JSON
```

Paramètres optionnels :

| Paramètre               | Description                                                                                    |
| ----------------------- | ---------------------------------------------------------------------------------------------- |
| `--pdf`                 | Chemin du PDF de l'atlas ; par défaut `resources/Paxinos脑图谱(第五版)-示意图.pdf` dans ce répertoire |
| `--page`                | Numéro de page du PDF (à partir de 1), soit le numéro de la figure plus 6                      |
| `--abbr`                | Abréviation du noyau, identique à l'étiquette de la page, par exemple `AD`, `MD`, `AVDM`       |
| `--merge`               | Fusion de régions : mesure les abréviations données à `--abbr` comme une seule région ; au moins deux abréviations |
| `--dpi`                 | Résolution de rendu pour la segmentation, 900 par défaut ; à porter à 1200 pour les petites régions |
| `--window`              | Rayon de la fenêtre autour de l'étiquette (mm), 0,8 par défaut                                  |
| `--min-area/--max-area` | Plage d'aire des candidats (mm²), 0,01 à 1,5 par défaut                                        |
| `--out`                 | Répertoire de sortie, `output/` dans ce répertoire par défaut                                  |
| `--list`                | Affiche tous les candidats de la fenêtre pour vérification manuelle                            |
| `--no-save`             | Affiche les résultats sans écrire de fichier                                                   |

Le répertoire de sortie contient :

- `nucleus_<abréviation>_p<page>_<gauche/droite>.png` : région cible colorée, avec grille de 0,5 mm et rectangle englobant en surimpression
- `measure_<abréviation>_p<page>.json` : paramètres de calibration, plages des deux côtés, barycentres, coordonnées d'injection, liste des candidats
- `merge_<abréviation1>-<abréviation2>_p<page>_<gauche/droite>.png` : image coloriée de l'union lors de la fusion de régions
- `measure_merge_<abréviation1>-<abréviation2>_p<page>.json` : résultat de la fusion (plage de l'union, aire de l'union, barycentre commun, aires des membres, liste des candidats)

En fusion de régions (`--merge`), les membres sont mesurés comme une seule région : la plage de l'union (ML / DV), l'aire de l'union et le barycentre commun sont fournis, ainsi que l'aire de chaque membre et la somme des aires des membres. Les chevauchements entre membres ne sont pas comptés deux fois dans l'aire de l'union.

La sous-commande `find` ne prend pas `--page` ; elle recherche l'abréviation dans toutes les pages du PDF et affiche une ligne par page trouvée :

```text
AD  第 43 页  Figure 37  Bregma -0.71 mm  标签 2 处
共扫描 N 页，命中 M 页，用时 T s
```

Le numéro de page est celui du PDF, `Figure` est le numéro de figure (page moins 6), et `Bregma -` signifie que le bregma n'a pas pu être lu sur cette page. Si aucune page standard ne correspond dans tout le PDF et que la recherche se rabat sur les correspondances textuelles brutes, la ligne se termine par `（非标准页，未按图谱页过滤）` (page non standard, non filtrée par page de figure). `--json PATH` écrit le résultat complet (boîtes des étiquettes et coordonnées de chaque page trouvée) dans un fichier JSON.

En cas d'échec, la commande s'arrête sur une erreur dont le message reprend les mêmes consignes que le panneau d'erreur de l'interface (« 出错了 ») (la formulation peut varier légèrement). Si le chemin du PDF est vide, ou si le PDF est introuvable ou ne peut pas être ouvert, il est demandé de choisir le PDF schématique avec « Parcourir… », ou de placer le fichier dans `resources/` à côté du programme sous le nom `Paxinos脑图谱(第五版)-示意图.pdf`. Si l'abréviation est introuvable dans tout le PDF, il est demandé de vérifier que l'abréviation correspond exactement à l'étiquette imprimée (sensible à la casse ; chiffres et espaces à saisir tels quels), qu'elle figure bien dans l'atlas schématique, et que le PDF est bien celui de la 5e édition schématique.

### Interface graphique

Sous Windows, double-cliquer sur `run_gui.bat` (il privilégie `build_env\Scripts\python.exe` et revient au `python` du système), ou exécuter `python paxinos_gui.py`. Le manuel complet se trouve un niveau au-dessus : `使用说明.md` / `使用说明.pdf`.

- Trois cartes en haut : **paramètres de mesure** (PDF de l'atlas, répertoire de sortie, page du PDF, abréviation du noyau, fusion de régions, mode d'exécution), une carte **paramètres avancés** repliable (dpi de rendu, rayon de fenêtre, aire min / max, lister les candidats, ne pas enregistrer) et une **barre d'actions** (`查找核团` / `开始测量` / `显示详细日志` / `打开输出目录` / `打开临时目录`, avec l'état à droite).
- En dessous, partagé gauche / droite : la carte **résultat de mesure** affiche en deux colonnes gauche / droite la plage ML, la plage DV et `x (ML) / y (AP) / z (DV)`, avec « copier les coordonnées » et des détails dépliables (aire, barycentre, hauteur de la surface cérébrale, profondeur) ; à droite, deux onglets, **résultats de recherche** et **image annotée**, partagent la même visionneuse (pagination, zoom Ctrl+molette 25 %–800 %, glisser pour déplacer, focus sur les étiquettes, étiquette suivante). « Rechercher le noyau » affiche les pages trouvées dans l'onglet des résultats et remplit le numéro de page ; après une mesure, l'onglet image annotée montre les fichiers `nucleus_*` / `merge_*` générés.
- Les paramètres invalides affichent un message rouge sous le champ ; les erreurs d'exécution ouvrent un panneau d'erreur non bloquant avec une explication en langage clair et des détails techniques dépliables ; les diagnostics sont écrits sous `%APPDATA%\PaxinosMeasure\logs\`.
- Les paramètres principaux, l'état du panneau avancé et celui du panneau de journal sont enregistrés dans `%APPDATA%\PaxinosMeasure\config.json` (les anciens champs restent lisibles).

---

## Précision et limites

- Le résidu de calibration est généralement inférieur à 1 pt (environ 0,015 mm) ; après alignement sur la grille, l'incertitude sur l'origine est d'environ ±0,02 mm, du même ordre que l'écart avec une lecture manuelle sur la figure.
- Seul le PDF schématique est pris en charge (traits vectoriels). Les planches colorées sont des bitmaps photographiques dont les frontières ne peuvent pas être segmentées par couleur et composantes connexes.
- Le noyau doit former une région fermée sur la figure. Si une frontière n'est pas tracée ou si la lacune est trop grande, la région fusionne avec une voisine et son aire devient anormalement grande. Il faut alors examiner les candidats avec `--list` et ajuster `--min-area/--max-area`, ou mesurer la région voisine puis corriger manuellement.
- Pour les noyaux dont l'étiquette est dessinée à l'extérieur avec une ligne de rappel, le centre de la fenêtre doit être déplacé à la main vers le noyau, ou la bonne région localisée avec `--list`.
- L'aire et le barycentre décrivent la frontière dessinée, non la frontière histologique. Utiliser les plages et les barycentres pour les figures et les statistiques.

---

## Fichiers

| Fichier            | Rôle                                                                                 |
| ------------------ | ------------------------------------------------------------------------------------ |
| `atlas_core.py`    | Extraction texte/vecteurs, calibration de page, extrêmes du contour, rendu de région |
| `atlas_nucleus.py` | Segmentation des composantes connexes du noyau, sélection de région, conversion des coordonnées, image annotée |
| `atlas_search.py`  | Recherche de pages par abréviation dans tout le PDF, rendu de la page entière et marquage des étiquettes |
| `paxinos_auto.py`  | Point d'entrée en ligne de commande (calibrate / outline / nucleus / all / find) |
| `paxinos_viewer.py` | Composant visionneuse d'images partagé par les deux volets d'affichage (résultats de recherche et image annotée) |
| `paxinos_gui.py`   | Interface graphique tkinter (carte de résultat, visionneuse à deux onglets, validation en ligne, panneau d'erreur en langage clair) ; partage la logique de mesure avec la CLI et sert de point d'entrée PyInstaller |
| `gui_theme.py`     | Thème de l'interface et fabriques de widgets (couleurs, polices, cartes, lignes de champ, info-bulles, icônes) |
| `gui_errors.py`    | Traduit les exceptions en panneaux d'erreur en langage clair et écrit les journaux de diagnostic |
| `run_gui.bat`      | Lanceur Windows (privilégie le Python de `build_env`, revient au `python` du système) |
| `requirements.txt` | Dépendances : pymupdf, numpy, opencv-python, pillow                                  |

---

## Vérification de reproduction (page 43 / Figure 37 / Bregma -0,71 mm)

```text
calibration : X0=391.54 pt  YR0=21.10 pt  YB0=421.68 pt  MM=69.08 pt/mm
contour :     point le plus haut DV_bregma 0.26 / interauriculaire +5.54 ; à la ligne médiane 0.42 ; point le plus bas DV_bregma 6.01 / interauriculaire -0.21
AD   gauche : ML -0.94 .. -0.49  DV 2.61 .. 3.15  aire 0.081 mm²  barycentre (-0.70, 2.84)
AD   droite : ML +0.52 .. +0.94  DV 2.64 .. 3.16  aire 0.078 mm²  barycentre (+0.70, 2.86)
     coordonnées d'injection : x(ML)=±0.70  y(AP)=-0.71  z(DV)=2.85 mm (gauche 2.84 / droite 2.86)
     surface cérébrale à cette ML : DV_bregma≈0.3, profondeur depuis la surface≈2.56 mm (gauche 2.57 / droite 2.55)
```

L'écart avec les valeurs obtenues par la procédure manuelle initiale ne dépasse pas 0,02 mm ; il provient de la position de l'origine de calibration sur la grille de graduation (décalage systématique entre le centre des chiffres de l'échelle et les traits).

---

## Structure du projet

```text
Paxinos_auto/
├── paxinos_auto.py
├── paxinos_gui.py
├── paxinos_viewer.py
├── gui_theme.py
├── gui_errors.py
├── atlas_core.py
├── atlas_nucleus.py
├── atlas_search.py
├── run_gui.bat
├── requirements.txt
├── PaxinosMeasure.spec
├── .gitignore
├── docs/
│   ├── README.md
│   ├── README.zh-CN.md
│   └── README.fr.md
├── resources/
│   └── Paxinos脑图谱(第五版)-示意图.pdf    # à fournir séparément, non versionné
└── output/                                 # généré à l'exécution
```

`使用说明.md` et `使用说明.pdf` se trouvent au niveau supérieur (fichiers de diffusion) et ne sont pas versionnés dans ce dépôt. Aucun `PaxinosMeasure.exe` n'est fourni ; construisez-le si besoin avec PyInstaller et `PaxinosMeasure.spec`.

`build_env/` et `dist/` sont l'environnement local d'exécution / packaging et sa sortie, exclus par `.gitignore`.
