<h1 align="center">Outil de mesure automatique de l'atlas de Paxinos</h1>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="python">
  <img src="https://img.shields.io/badge/segmentation-OpenCV-5C3EE8?logo=opencv&logoColor=white" alt="OpenCV">
  <img src="https://img.shields.io/badge/version-1.0.0-blue" alt="version">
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

Les étapes algorithmiques, les seuils et les conventions internes de la calibration, des extrêmes du contour, de la segmentation des noyaux et de la fusion de régions sont documentés dans [llms.md](llms.md) (en chinois).

---

## Utilisation du script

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

| Paramètre               | Description                                                                              |
| ----------------------- | ---------------------------------------------------------------------------------------- |
| `--pdf`                 | Chemin du PDF de l'atlas, par défaut `resources/Paxinos脑图谱(第五版)-示意图.pdf`        |
| `--page`                | Numéro de page du PDF (à partir de 1), soit le numéro de la figure + 6                  |
| `--abbr`                | Abréviation du noyau, identique à l'étiquette de la page, par exemple `AD`, `MD`, `AVDM` |
| `--merge`               | Fusion de régions : mesure les abréviations de `--abbr` comme une seule région ; au moins deux |
| `--dpi`                 | Résolution de rendu, 900 par défaut ; à porter à 1200 pour les petites régions           |
| `--window`              | Rayon de la fenêtre autour de l'étiquette (mm), 0,8 par défaut                           |
| `--min-area/--max-area` | Plage d'aire des candidats (mm²), 0,01 – 1,5 par défaut                                  |
| `--out`                 | Répertoire de sortie, `output/` par défaut                                               |
| `--list`                | Affiche tous les candidats de la fenêtre pour vérification manuelle                      |
| `--no-save`             | Affiche les résultats sans écrire de fichier                                             |

### Fichiers de sortie

| Fichier                                                     | Contenu                                                                                 |
| ----------------------------------------------------------- | --------------------------------------------------------------------------------------- |
| `nucleus_<abréviation>_p<page>_<left/right>.png`   | Région cible colorée, avec grille de 0,5 mm et rectangle englobant en surimpression     |
| `measure_<abréviation>_p<page>.json`                        | Paramètres de calibration, plages des deux côtés, barycentres, coordonnées d'injection, liste des candidats |
| `merge_<abréviation1>-<abréviation2>_p<page>_<left/right>.png` | Image fusionnée : boîtes pleines pour la plage de chaque membre, boîte pointillée pour l'enveloppe de l'union |
| `measure_merge_<abréviation1>-<abréviation2>_p<page>.json`  | Plage de l'enveloppe de l'union, aire de l'union, barycentre commun, aires des membres, liste des candidats |

`--merge` mesure plusieurs régions comme une seule : la plage de l'union (ML / DV), l'aire de l'union et le barycentre commun sont fournis, ainsi que l'aire de chaque membre et la somme des aires ; les chevauchements ne sont pas comptés deux fois.

### Recherche de pages par abréviation (`find`)

Ne prend pas `--page` ; la sous-commande recherche l'abréviation dans toutes les pages du PDF et affiche une ligne par page trouvée :

```text
AD  第 43 页  Figure 37  Bregma -0.71 mm  标签 2 处
共扫描 N 页，命中 M 页，用时 T s
```

- Le numéro de page est celui du PDF et `Figure` est le numéro de figure (page moins 6) ; `Bregma -` signifie que le bregma n'a pas pu être lu sur cette page.
- Si aucune page standard ne correspond dans tout le PDF et que la recherche se rabat sur les correspondances textuelles brutes, la ligne se termine par `（非标准页，未按图谱页过滤）` (page non standard, non filtrée par page de figure).
- `--json PATH` écrit le résultat complet (boîtes des étiquettes et coordonnées de chaque page trouvée) dans un fichier JSON.

En cas d'échec, la commande s'arrête sur une erreur dont le message reprend les mêmes consignes que le panneau d'erreur de l'interface (« 出错了 ») (la formulation peut varier légèrement) :

- **PDF introuvable** : choisir le PDF schématique avec « Parcourir… », ou placer le fichier dans `resources/` à côté du programme sous le nom `Paxinos脑图谱(第五版)-示意图.pdf`.
- **Abréviation introuvable** : vérifier que l'abréviation correspond exactement à l'étiquette imprimée (sensible à la casse ; chiffres et espaces à saisir tels quels), qu'elle figure bien dans l'atlas schématique, et que le PDF est bien celui de la 5e édition schématique.

---

## Interface graphique (GUI)

Pour plus de détails, voir [使用说明.md](../../使用说明.md)

L'interface est réalisée avec **PySide6 (Qt)**. Sous Windows, double-cliquer sur `run_gui_qt.bat` (il privilégie `build_env\Scripts\python.exe` et revient au `python` du système), ou exécuter `python paxinos_gui_qt.py`. Le manuel complet se trouve un niveau au-dessus : `使用说明.md` / `使用说明.pdf`. L'ancienne interface tkinter est archivée dans `legacy_tkinter/` ; elle n'est plus exécutée ni empaquetée.

**Disposition**

- Trois cartes en haut : **paramètres de mesure** (PDF de l'atlas, répertoire de sortie, page du PDF, abréviation du noyau, fusion de régions, mode d'exécution), une carte **paramètres avancés** repliable (dpi de rendu, rayon de fenêtre, aire min / max, lister les candidats, ne pas enregistrer) et une **barre d'actions** (`查找核团` / `开始测量` / `显示详细日志` / `打开输出目录` / `打开临时目录`, état à droite).
- En dessous, partage gauche / droite : la carte **résultat de mesure** à gauche, les onglets **résultats de recherche** et **image annotée** à droite.

**Résultat de mesure**

- Deux colonnes (gauche / droite) affichent la plage ML, la plage DV et `x (ML) / y (AP) / z (DV)`, avec « copier les coordonnées ».
- Les détails dépliables affichent l'aire, le barycentre, la hauteur de la surface cérébrale et la profondeur.
- En mode fusion, les libellés deviennent « ML enveloppe / DV enveloppe » (interface chinoise : 「ML 包络 / DV 包络」 ; en mode noyau unique ils restent « ML plage / DV plage »), avec une info-bulle expliquant que l'enveloppe inclut le vide entre noyaux ; les détails dépliés listent la plage et l'aire réelles de chaque membre.
- Le haut de la carte résume les étiquettes introuvables et les échecs de segmentation ; un côté dont tous les membres sont en échec affiche `-`.

**Résultats de recherche et image annotée**

- Les deux onglets partagent la même visionneuse : pagination, zoom Ctrl + molette 25 %–800 %, glisser pour déplacer, focus sur les étiquettes, étiquette suivante.
- « Rechercher le noyau » affiche les pages trouvées dans l'onglet des résultats et remplit le numéro de page ; après une mesure, l'onglet image annotée montre les fichiers `nucleus_*` / `merge_*` générés.
- Avec plusieurs abréviations, les pages trouvées sont regroupées par abréviation et le positionnement initial part de la première abréviation.

**Messages et journaux**

- Les paramètres invalides affichent un message sous le champ correspondant.
- Les erreurs d'exécution ouvrent un panneau d'erreur non bloquant avec une explication en langage clair et des détails techniques dépliables.
- Les diagnostics sont écrits sous `%APPDATA%\PaxinosMeasure\logs\` ; les paramètres principaux et l'état des panneaux sont enregistrés dans `%APPDATA%\PaxinosMeasure\config.json`.

---

## Précision et limites

- **Précision** : le résidu de calibration est généralement inférieur à 1 pt (environ 0,015 mm) et l'incertitude sur l'origine est d'environ ±0,02 mm, du même ordre que l'écart avec une lecture manuelle sur la figure.
- **PDF schématique uniquement** (traits vectoriels). Les planches colorées sont des bitmaps photographiques dont les frontières ne peuvent pas être segmentées par couleur et composantes connexes.
- **Le noyau doit former une région fermée.** Si une frontière n'est pas tracée ou si la lacune est trop grande, la région fusionne avec une voisine et son aire devient anormalement grande ; examiner alors les candidats avec `--list` et ajuster `--min-area/--max-area`, ou mesurer la région voisine puis corriger manuellement.
- **Étiquette dessinée à l'extérieur du noyau (avec une ligne de rappel)** : le centre de la fenêtre doit être déplacé à la main vers le noyau, ou la bonne région localisée avec `--list`.
- **L'aire et le barycentre décrivent la frontière dessinée**, non la frontière histologique ; utiliser les plages et les barycentres pour les figures et les statistiques.
- **Le résultat fusionné est une enveloppe** : la plage peut inclure du vide entre noyaux et ne représente pas l'étendue d'un noyau unique ; du fait du retrait de barrière, des noyaux adjacents perdent environ 0,03–0,04 mm à leur frontière commune ; les fragments coupés par les étiquettes ou les traits sont fusionnés automatiquement et, si l'union dépasse l'aire maximale, le calcul revient au bloc principal avec un avertissement.

---

## Fichiers

| Fichier            | Rôle                                                                                 |
| ------------------ | ------------------------------------------------------------------------------------ |
| `atlas_core.py`    | Extraction texte/vecteurs, calibration de page, extrêmes du contour, rendu de région |
| `atlas_nucleus.py` | Segmentation des composantes connexes du noyau, sélection de blocs par appartenance à l'étiquette et fusion de fragments, enveloppe de fusion et boîtes des membres, conversion des coordonnées, image annotée |
| `atlas_search.py`  | Recherche de pages par abréviation dans tout le PDF, rendu de la page entière et marquage des étiquettes |
| `paxinos_auto.py`  | Point d'entrée en ligne de commande (calibrate / outline / nucleus / all / find) |
| `paxinos_gui_qt.py` | Interface graphique PySide6/Qt (fenêtre principale : cartes de paramètres, barre d'actions, carte de résultat et visionneuses à deux onglets, validation en ligne, panneau d'erreur) ; partage la logique de mesure avec la CLI |
| `qt_theme.py`      | Thème Qt / QSS et fabriques de widgets |
| `qt_errors.py`     | Classification des erreurs, panneau d'erreur non bloquant et journaux de diagnostic |
| `qt_result_card.py` | Carte de résultat de mesure Qt (coordonnées, plages, indicateurs détaillés, copie des coordonnées) |
| `paxinos_viewer_qt.py` | Visionneuse d'images Qt (pagination, zoom et déplacement, focus sur les étiquettes) |
| `run_gui_qt.bat`   | Lanceur Windows (privilégie le Python de `build_env`, revient au `python` du système, met en pause en cas d'échec) |
| `build_qt.bat`     | Script d'empaquetage Windows (appelle `build_env\Scripts\python.exe -m PyInstaller --noconfirm PaxinosMeasure_qt.spec`) |
| `PaxinosMeasure_qt.spec` | Configuration PyInstaller de la version PySide6 en mode onedir (point d'entrée `paxinos_gui_qt.py`) ; copie le PDF de l'atlas dans `resources\` à côté de l'exe après la construction |
| `PaxinosMeasure_qt_onefile.spec` | Configuration PyInstaller de la version PySide6 en mode fichier unique (même point d'entrée) ; intègre le PDF de l'atlas dans l'exe via `datas` ; commande : `python -m PyInstaller --noconfirm PaxinosMeasure_qt_onefile.spec` |
| `paxinos_gui.py`, `paxinos_viewer.py`, `gui_theme.py`, `gui_errors.py` | Implémentation archivée de l'interface tkinter, dans `legacy_tkinter/` ; plus exécutée ni empaquetée |
| `run_gui.bat`      | Ancien lanceur tkinter archivé, dans `legacy_tkinter/` |
| `PaxinosMeasure.spec` | Ancienne configuration PyInstaller de la version tkinter, archivée dans `legacy_tkinter/` (conservée uniquement comme archive historique) |
| `requirements.txt` | Dépendances : pymupdf, numpy, opencv-python-headless, pillow, PySide6-Essentials (>=6.8) |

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
├── paxinos_gui_qt.py
├── paxinos_viewer_qt.py
├── qt_theme.py
├── qt_errors.py
├── qt_result_card.py
├── atlas_core.py
├── atlas_nucleus.py
├── atlas_search.py
├── run_gui_qt.bat
├── build_qt.bat
├── PaxinosMeasure_qt.spec
├── PaxinosMeasure_qt_onefile.spec
├── requirements.txt
├── legacy_tkinter/                         # couche d'interface tkinter archivée
│   ├── README.md
│   ├── paxinos_gui.py
│   ├── paxinos_viewer.py
│   ├── gui_theme.py
│   ├── gui_errors.py
│   ├── run_gui.bat
│   └── PaxinosMeasure.spec
├── .gitignore
├── docs/
│   ├── README.md
│   ├── README.zh-CN.md
│   ├── README.fr.md
│   └── llms.md
├── resources/
│   └── Paxinos脑图谱(第五版)-示意图.pdf    # à fournir séparément, non versionné
└── output/                                 # généré à l'exécution
```

`使用说明.md` et `使用说明.pdf` se trouvent au niveau supérieur (fichiers de diffusion) et ne sont pas versionnés dans ce dépôt. Aucun `PaxinosMeasure.exe` n'est inclus dans le dépôt (les produits se trouvent dans le répertoire parent). Deux formes d'empaquetage coexistent désormais : onedir utilise `PaxinosMeasure_qt.spec` (via `build_qt.bat`, soit `python -m PyInstaller --noconfirm PaxinosMeasure_qt.spec`) et produit le dossier parent `PaxinosMeasure\` (`PaxinosMeasure.exe` + `_internal\` + `resources\`, ce dernier contenant le PDF de l'atlas), avec le démarrage le plus rapide ; le mode fichier unique utilise `PaxinosMeasure_qt_onefile.spec` (`python -m PyInstaller --noconfirm PaxinosMeasure_qt_onefile.spec`), intègre le PDF de l'atlas dans l'exe via `datas` et produit `PaxinosMeasure.exe` dans le répertoire parent (fichier unique d'environ 140 Mo, coexistant avec `PaxinosMeasure\`) ; il s'extrait dans un répertoire temporaire à chaque lancement et démarre donc plus lentement. L'ancienne configuration `legacy_tkinter/PaxinosMeasure.spec` (version tkinter) est conservée uniquement comme archive historique ; elle n'est plus utilisée pour l'empaquetage.

`build_env/` et `dist/` sont l'environnement local d'exécution / packaging et sa sortie, exclus par `.gitignore`.
