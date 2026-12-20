# AROME Solar Forecast : une prévision solaire gratuite pour Home Assistant, qui apprend votre toit

[![Validate](https://github.com/MariusTechLab/arome-solar-forecast/actions/workflows/validate.yml/badge.svg)](https://github.com/MariusTechLab/arome-solar-forecast/actions/workflows/validate.yml)
[![Release](https://img.shields.io/github/v/release/MariusTechLab/arome-solar-forecast)](https://github.com/MariusTechLab/arome-solar-forecast/releases)
[![HACS](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/hacs/default)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

*[English version](README.md)*

**Combien vont produire mes panneaux solaires aujourd'hui et demain, et à
quelle heure lancer la machine à laver ?** Cette intégration répond par une
prévision pour chaque quart d'heure, corrigée chaque nuit avec ce que vos
panneaux ont vraiment produit.

- **Pensée pour la France et ses voisins** : elle s'appuie sur le modèle AROME
  de Météo-France (maille de 2,5 km), avec cinq autres modèles météo comme
  deuxième avis.
- **Elle apprend votre toit** : arbres, bâtiments, salissure, puissance réelle
  des panneaux. Plusieurs méthodes sont comparées chaque nuit sur vos propres
  données, et la meilleure du moment est utilisée.
- **Elle montre ses erreurs** : les prévisions vraiment annoncées sont
  enregistrées puis notées. Ajoutez Solcast, Helios Forecast ou un autre
  capteur de prévision, et voyez lequel fait le mieux **chez vous**.
- **Gratuite, sans compte ni clé d'API.** Votre production reste dans Home
  Assistant : le service météo [Open-Meteo](https://open-meteo.com/) ne reçoit
  que l'emplacement et l'orientation des panneaux.

![Erreur des prévisions annoncées le matin, sur 36 jours : 57 % pour AROME sans apprentissage, 44 % avec les facteurs de correction, 43 % avec le modèle physique ou l'apprentissage automatique, 36 % avec le multi-modèles](https://raw.githubusercontent.com/MariusTechLab/arome-solar-forecast/main/docs/img/learning-fr.svg)

*Prévisions annoncées à 7 h, sur 36 jours du 13 novembre au 19 décembre 2026,
dans une maison en France. Erreur horaire rapportée à la production. Les
journées d'hiver produisent peu, donc les pourcentages sont élevés : sur 91
jours depuis septembre, l'erreur rejouée passe de 44 % à 22 %. Votre résultat
sera différent. [Méthode, résultats complets et limites](docs/benchmark.md), en
anglais.*

**[Installer](#installation)** · **[Comparer avec les autres prévisions](#quelle-prévision-solaire-choisir-)** · **[Trouver la meilleure heure pour un appareil](#meilleure-heure-pour-lancer-un-appareil)** · **[Questions fréquentes](#questions-fréquentes)**

## Fonctionnalités

- **Prévision au quart d'heure** pour aujourd'hui et demain, en kW, à partir
  du rayonnement reçu sur le plan des panneaux et de la température de l'air.
- **Modèle physique** :
  - température des cellules et coefficient de température ;
  - rendement du système et de l'onduleur ;
  - **écrêtage par l'onduleur** ;
  - **plusieurs pans de toit** (est/ouest...) ;
  - **facteurs d'ombrage par heure**, en option.
- **Capteurs prêts à l'emploi** :
  - énergie du jour, du lendemain, restante aujourd'hui, de l'heure en cours
    et de l'heure suivante ;
  - puissance maintenant, dans 30 minutes et dans une heure ;
  - pic de puissance et heure du pic, aujourd'hui et demain.
- **Apprend de votre production** (intégration, en option) : facteurs de
  correction, modèle physique direct/diffus, apprentissage automatique,
  multi-modèles et prévision immédiate par satellite, notés chaque nuit sur vos
  propres données ; le meilleur du moment est utilisé.
- **Meilleure heure pour lancer un appareil** : une action donne la meilleure
  heure de départ, aujourd'hui ou demain, selon la durée et la puissance.
- **Courbe de prévision du tableau de bord Énergie** (intégration) : la
  production attendue s'affiche à côté de la production réelle.
- **Attribut compatible Solcast** : `detailedForecast`, avec `period_start` et
  `pv_estimate` (kW, par demi-heure), sur les capteurs du jour et du
  lendemain. Les modèles Jinja écrits pour Solcast fonctionnent en changeant
  simplement l'entité. L'action `arome_solar_forecast.get_forecast` renvoie la
  même liste.
- **Robuste** : si Open-Meteo ne répond pas, l'intégration garde la dernière
  prévision jusqu'à 6 heures. Les gros attributs de prévision ne sont pas
  enregistrés dans l'historique.
- **Contrôle quotidien de la prévision** (package) : enregistre chaque jour
  les prévisions de la veille et du matin, la production réelle et l'écart.
  Il fonctionne pour AROME et pour toute autre prévision à comparer (Solcast,
  Forecast.Solar...).
- **Banc d'essai** : classe plus de 8 modèles météo à partir de votre
  historique de production, grâce aux prévisions archivées.
- **Interface et noms d'entités** en français et en anglais.
- **Testé** : le calcul de l'intégration et chaque modèle Jinja du package
  sont comparés à une implémentation indépendante de la formule, à chaque
  modification (CI). Les validations officielles de Home Assistant (hassfest)
  et de HACS tournent aussi à chaque commit.

## Quelle prévision solaire choisir ?

Vérifié en décembre 2026 dans la documentation de chaque projet. Toutes
alimentent le tableau de bord Énergie.

| | AROME Solar Forecast | [Solcast](https://github.com/BJReplay/ha-solcast-solar) | [Forecast.Solar](https://www.home-assistant.io/integrations/forecast_solar/) | [Open-Meteo Solar Forecast](https://github.com/rany2/ha-open-meteo-solar-forecast) | [Helios Forecast](https://github.com/ReikanYsora/Helios-Forecast) |
|---|---|---|---|---|---|
| Fonctionne sans compte | oui | non, clé d'API et nombre d'appels limité par jour | oui, pour un seul pan de toit | oui | oui |
| Ombrage | appris, ou saisi à la main | appris, ou saisi à la main | atténuation matin et soir à la main | fichier d'horizon ou atténuation à la main | appris |
| Source météo | AROME et 5 autres modèles | son propre service satellite | son propre service | Open-Meteo, modèle au choix | Open-Meteo |
| Note les autres prévisions chez vous | oui | non | non | non | non |
| Estimation basse / haute (P10/P90) | non | oui | non | non | oui |
| Durée couverte | aujourd'hui et demain | jusqu'à 14 jours | aujourd'hui et demain | 7 jours | 7 jours |

**Choisissez celle-ci** si vous habitez en France ou à côté, si vous voulez
savoir à quel point la prévision est juste chez vous, ou prévoir vos appareils
pour aujourd'hui et demain. **Choisissez-en une autre** s'il vous faut une
semaine de prévision, une fourchette P10/P90 ou la charge prévue d'une batterie.
Vous pouvez aussi en installer deux, et laisser celle-ci noter les deux.

## Prérequis

- **Un lieu couvert par AROME** : la France et les régions voisines,
  environ de 37,5 à 55,4° N et de 12° O à 16° E. Ailleurs, choisissez un
  autre modèle (choix automatique d'Open-Meteo, ICON-D2, ICON-EU, Harmonie,
  ECMWF). Le banc d'essai indique lequel convient à votre site.
- **Intégration** : Home Assistant 2025.2 ou plus récent. La Marketplace (HACS)
  est intégrée à Home Assistant depuis la version 2026.11 ; avant, installez
  HACS.
- **Package** : Home Assistant 2024.10 ou plus récent, et Python 3.10 ou plus
  récent sur n'importe quel ordinateur pour le générateur. Le générateur est
  facultatif : le package peut aussi se modifier à la main.

## Installation

En un clic, depuis un navigateur où votre Home Assistant est ouvert :

[![Ouvrir ce dépôt dans la Marketplace de votre Home Assistant.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=MariusTechLab&repository=arome-solar-forecast&category=integration)

Puis, après le téléchargement et le redémarrage :

[![Lancer la configuration d'AROME Solar Forecast sur votre Home Assistant.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=arome_solar_forecast)

Ou à la main :

1. Ouvrez **Paramètres → Marketplace** (Home Assistant 2026.11 ou plus récent)
   ou **HACS** (versions plus anciennes). Aucun dépôt personnalisé à ajouter :
   l'intégration est dans la liste par défaut.
2. Cherchez **AROME Solar Forecast**, installez-la, puis redémarrez Home
   Assistant si c'est demandé.
3. Allez dans **Paramètres → Appareils et services → Ajouter une intégration
   → AROME Solar Forecast**. Indiquez la puissance crête, l'inclinaison et
   l'orientation des panneaux (comme sur une boussole : 180 = sud), ainsi que
   la limite de l'onduleur. La position de la maison est proposée par défaut.
4. En option, dans le menu **Configurer** de l'intégration : deuxième et
   troisième pans de toit, rendements, coefficient de température, facteurs
   d'ombrage par heure, modèle météo, intervalle de mise à jour.
5. Conseillé : dans **Configurer**, cochez **Correction automatique** et
   choisissez votre capteur de production, pour que la prévision apprenne votre
   toit.
6. Pour le tableau de bord Énergie : **Paramètres → Tableaux de bord →
   Énergie → Panneaux solaires → votre capteur de production → Prévision de
   production solaire → AROME Solar Forecast**.

Vous pouvez ajouter plusieurs installations (maisons, toitures), chacune
comme une entrée séparée.

## Installation sous forme de package YAML

### 1. Générer le package

```bash
python tools/generate_package.py \
    --latitude 45.76 --longitude 4.84 \
    --array kwp=3.0,tilt=30,azimuth=180 \
    --inverter-kw 2.5 --lang fr \
    --output arome_solar_forecast.yaml
```

- **`azimuth`** est la direction des panneaux, comme sur une boussole :
  180 = sud, 90 = est, 270 = ouest. Open-Meteo et Solcast utilisent d'autres
  conventions : voir le [tableau des conventions](docs/how-it-works.md#azimuth-conventions).
- **`--array`** se répète pour chaque pan de toit, par exemple
  `--array kwp=2,tilt=20,azimuth=90 --array kwp=2,tilt=20,azimuth=270`.
- **Toutes les options** : `python tools/generate_package.py --help` et la
  [référence](#référence-des-options).

Deux décimales de latitude et de longitude (environ 1 km) suffisent, car la
maille d'AROME est de 2,5 km.

### 2. L'ajouter à Home Assistant

1. Copiez le fichier dans votre dossier de configuration, par exemple
   `config/packages/arome_solar_forecast.yaml`.
2. Activez les packages dans `configuration.yaml`, si ce n'est pas déjà fait :

   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```

3. Vérifiez la configuration (**Outils de développement → YAML → Vérifier la
   configuration**), puis **redémarrez** Home Assistant. La première fois, un
   redémarrage complet est nécessaire pour charger l'intégration `rest`.
4. En option, excluez de l'historique les deux capteurs techniques, qui sont
   volumineux ([examples/recorder.yaml](examples/recorder.yaml)).

Les capteurs sont disponibles moins d'une minute après le redémarrage.

### Sans Python

Copiez [packages/arome_solar_forecast.yaml](packages/arome_solar_forecast.yaml),
puis modifiez deux endroits :

- **l'URL `resource:`** : `latitude`, `longitude`, `tilt` et `azimuth`, avec
  la **convention d'Open-Meteo** (0 = sud, −90 = est, 90 = ouest) ;
- **le début du modèle `detailedForecast15`** :
  - `kwp` dans `arrays` ;
  - `ac_limit`, la limite de l'onduleur en kW, ou `none` s'il n'y en a pas ;
  - les rendements ;
  - les 24 facteurs `shading` (la position dans la liste correspond à l'heure
    locale).

## Capteurs

### Intégration

Les identifiants des entités suivent le nom de l'entrée et la langue de Home
Assistant. Avec le nom par défaut et Home Assistant en français :
`sensor.arome_solar_forecast_energie_aujourd_hui`...

| Capteur | Unité | Description |
|---|---|---|
| Énergie aujourd'hui / demain | kWh | attributs `detailedForecast` (30 min), `detailedForecast15` (15 min), `complete` |
| Énergie restante aujourd'hui | kWh | de maintenant à minuit |
| Énergie heure en cours / heure suivante | kWh | |
| Puissance maintenant / dans 30 minutes / dans 1 heure | W | statistiques à long terme |
| Pic de puissance aujourd'hui / demain | W | |
| Heure du pic aujourd'hui / demain | horodatage | |
| Dernière mise à jour | horodatage | diagnostic ; attribut `stale` si le dernier appel a échoué |
| Facteur de correction | | diagnostic, avec la correction automatique |
| Méthode de prévision | | diagnostic, avec la correction automatique : méthode utilisée aujourd'hui, scores |
| Prévision multi-modèles | kWh | avec la correction automatique : aujourd'hui, attributs `energy_tomorrow`, `detailedForecast15`, `detailedForecast15_tomorrow` |

L'action `arome_solar_forecast.get_forecast` (`days`, `resolution` : `30min`
ou `15min`) renvoie `{model, updated, forecast: [{period_start, pv_estimate}]}`.

### Correction automatique

Dans **Configurer**, cochez **Correction automatique** et choisissez votre
capteur de production solaire : énergie en kWh (totale ou du jour) ou
puissance en W ou kW, avec statistiques à long terme. Chaque nuit à 03:17 (ou dès le retour d'internet s'il était coupé),
ainsi qu'au démarrage, l'intégration compare heure par heure les prévisions
AROME archivées des 14 derniers jours à votre production réelle, et apprend un
facteur de correction pour chaque créneau de la journée : 30 minutes par
défaut, ou 15 minutes ou 1 heure (option **Résolution de la correction** ; en
dessous d'une heure, elle utilise les statistiques à 5 minutes, que
l'enregistreur conserve 10 jours par défaut). Il prend en compte
l'ombrage (arbres, bâtiments), la salissure ou une puissance plus faible que
celle déclarée, comme l'atténuation automatique de Solcast, sans consommer de
quota d'API.

Tant qu'il y a peu de données, elle reste prudente :

- elle part de vos facteurs d'ombrage manuels (1 par défaut) ;
- une heure n'est pas modifiée tant qu'elle n'a pas 3 jours de données ;
- ensuite, le facteur se rapproche progressivement de la valeur mesurée :
  poids = jours / (jours + 7), soit environ à mi-chemin après 7 jours et aux
  deux tiers après 14 ;
- elle utilise la médiane des rapports quotidiens : une panne de l'onduleur ou
  une journée plus ensoleillée que prévu ne déplace pas le facteur ;
- les jours qui ne produisent presque rien alors que du soleil était prévu
  sont considérés comme des pannes et écartés ; les heures prévues sous 5 % de
  la puissance crête sont ignorées ;
- les facteurs restent entre 0,3 et 1,2 ;
- les heures sont comptées en heure solaire (UTC) : les facteurs restent justes
  lors des changements d'heure. Le capteur les affiche en heure locale.

Le capteur de diagnostic **Facteur de correction** affiche le facteur moyen.
Ses attributs donnent, pour chaque heure, le facteur, le nombre de jours, le
rapport médian et le poids. Les facteurs sont enregistrés et conservés après
un redémarrage.

### Prévision apprise

Avec la correction automatique, l'intégration apprend aussi de votre
production avec d'autres méthodes, chaque nuit après la correction :

- **Modèle physique** : la prévision est séparée en soleil direct et lumière
  diffuse sur le plan des panneaux. Un facteur est appris pour la part directe
  à chaque heure de la journée (arbres et bâtiments ne bloquent que le soleil
  direct) et un pour la part diffuse : une journée nuageuse ne fausse pas
  l'ombrage.
- **Apprentissage automatique** : boosting de gradient (numpy seul, rien à
  installer) sur les variables d'AROME (rayonnement direct et diffus, nuages
  bas, moyens et hauts, température, vent, humidité), un second avis du modèle
  ICON-D2 du DWD, la position du soleil et le modèle physique.
- **Prévision immédiate par satellite** : la même chose, plus l'observation
  Meteosat de l'heure précédente (archive satellite d'Open-Meteo, disponible
  environ 20 minutes après l'heure), pour l'heure en cours.
- **Multi-modèles** : la médiane de cinq modèles météo (AROME, ECMWF IFS 9 km,
  UK Met Office, MétéoSuisse, ICON-EU) alimente un ajustement physique, moyenné
  avec le même ajustement affiné par les ratios mesurés sur les 60 heures
  passées les plus ressemblantes. Cette méthode a aussi son propre capteur.

Chaque nuit, chaque méthode est rejouée sur les 14 derniers jours avec des
modèles entraînés uniquement sur les jours précédents, et celle qui a la plus
faible erreur horaire est utilisée, séparément pour aujourd'hui et pour
demain. Le modèle physique demande 7 jours de production, l'apprentissage 21 ;
d'ici là, les facteurs de correction sont utilisés. L'option **Méthode de
prévision** permet d'imposer une méthode. La courbe publiée garde la forme au
quart d'heure de la correction à l'intérieur de chaque heure, mise à l'échelle
de la valeur horaire de la méthode choisie.

Sur l'installation de test, erreur horaire rapportée à la production :

| Méthode | Aujourd'hui, annoncé (36 jours) | Demain, annoncé (36 jours) | Aujourd'hui, rejoué (91 jours) |
|---|---|---|---|
| AROME sans apprentissage | 57 % | 58 % | 44 % |
| Facteurs de correction (1.x) | 44 % | 45 % | 29 % |
| Modèle physique | 43 % | 43 % | 26 % |
| Apprentissage automatique | 43 % | 48 % | 25 % |
| **Multi-modèles** | **36 %** | **41 %** | **22 %** |

Annoncé : enregistré à l'avance, à 7 h pour le jour même et à 20 h pour le
lendemain, du 13 novembre au 19 décembre. Rejoué : chaque jour calculé avec les
seuls jours précédents, du 17 septembre au 19 décembre. Détails dans le
[banc d'essai](docs/benchmark.md), en anglais.

Le premier entraînement rejoue 14 jours et prend quelques minutes sur une
petite machine (environ 8 minutes sur un Raspberry Pi 4) ; ensuite, le calcul de la nuit prend
une à deux minutes.

Le capteur de diagnostic **Méthode de prévision** indique la méthode utilisée
aujourd'hui ; ses attributs donnent la méthode pour demain, l'état de la
prévision par satellite, les heures qu'il a réellement corrigées sur trois
jours (`satellite_hours`) et les scores de chaque méthode sur les 14 derniers
jours. Les prévisions de chaque méthode sont aussi enregistrées à 7 h pour la
journée et à 20 h pour le lendemain, puis notées une fois la production
connue (`scores_live`) : cela vérifie le rejeu sur ce qui a vraiment été
annoncé. Avec l'option **Prévisions à comparer**, d'autres capteurs de
prévision (Solcast, Helios Forecast...) sont enregistrés et notés de la même
façon : on voit sur sa propre installation laquelle fait le mieux.

L'action `arome_solar_forecast.get_history` renvoie tout le journal
d'évaluation (prévision horaire de chaque méthode et production réelle, jour
par jour), les scores et les paramètres appris ; avec `actual_days`, aussi la
production horaire des derniers jours ; avec `journal_days`, le journal horaire :
ce que chaque méthode annonçait pour le reste de la journée, heure après heure,
avec les données brutes du satellite et de la météo connues à ce moment, gardé
14 mois. `tools/replay.py` s'en sert pour comparer les méthodes sur vos
données (voir plus bas).

### Meilleure heure pour lancer un appareil

L'action `arome_solar_forecast.find_best_window` trouve la suite de quarts
d'heure consécutifs qui offre le plus d'énergie solaire utilisable, aujourd'hui
(à partir de maintenant) ou demain :

```yaml
action: arome_solar_forecast.find_best_window
data:
  duration: 75          # minutes, arrondies au quart d'heure supérieur
  day: tomorrow         # today (aujourd'hui) ou tomorrow (demain)
  power_kw: 2.0         # facultatif : le solaire au-delà de la puissance de l'appareil n'est pas compté
  base_load_kw: 0.35    # facultatif : consommation de la maison retirée d'abord
  after: "10:00:00"     # bornes facultatives
  before: "17:00:00"
response_variable: window
```

Elle renvoie `found`, `start`, `end`, `duration_minutes`, `usable_energy_kwh`
et `solar_energy_kwh`. À égalité, la fenêtre la plus tôt l'emporte. Exemple
d'usage : le soir, chercher la meilleure fenêtre de demain pour le
lave-vaisselle, puis le lancer avec un déclencheur horaire sur
`window.start`.

### Package YAML

Avec `--lang fr` :

| Entité | Unité | Description |
|---|---|---|
| `sensor.prevision_pv_arome_aujourd_hui` | kWh | énergie prévue aujourd'hui ; attribut `detailedForecast` |
| `sensor.prevision_pv_arome_demain` | kWh | énergie prévue demain ; attribut `detailedForecast` |
| `sensor.prevision_pv_arome_restante_aujourd_hui` | kWh | de maintenant à minuit |
| `sensor.prevision_pv_arome_puissance_maintenant` | W | puissance prévue pour le quart d'heure en cours |
| `sensor.prevision_pv_arome_puissance_dans_1_heure` | W | puissance prévue dans une heure |
| `sensor.prevision_pv_arome_pic_aujourd_hui` | W | quart d'heure le plus fort ; attribut `peak_time` |
| `sensor.prevision_pv_arome_courbe` | - | attribut `detailedForecast15` : 192 quarts d'heure |
| `sensor.prevision_pv_arome_donnees_brutes` | - | réponse d'Open-Meteo (technique) |

Sans `--lang fr`, les entités s'appellent `sensor.pv_forecast_arome_today`,
`..._tomorrow`, etc. Détails dans [le fonctionnement](docs/how-it-works.md).

## Utiliser la prévision

Les exemples ci-dessous utilisent les noms anglais par défaut.

Énergie encore attendue aujourd'hui :

```yaml
condition: numeric_state
entity_id: sensor.pv_forecast_arome_remaining_today
above: 3
```

Puissance prévue pour chaque demi-heure, comme avec Solcast :

```jinja
{% for x in state_attr('sensor.pv_forecast_arome_today', 'detailedForecast') %}
  {{ x.period_start }} : {{ x.pv_estimate }} kW
{% endfor %}
```

Exemples prêts à l'emploi :

- [examples/best_window.yaml](examples/best_window.yaml) : la meilleure heure
  de démarrage aujourd'hui pour un appareil d'une puissance et d'une durée
  données ;
- [examples/dashboard.yaml](examples/dashboard.yaml) : carte des entités,
  courbe prévision / réel, écarts quotidiens et courbe ApexCharts ;
- [examples/east_west_fr_with_check.yaml](examples/east_west_fr_with_check.yaml) :
  un package généré avec deux pans de toit, des noms en français, des facteurs
  d'ombrage et une comparaison quotidienne avec Solcast.

Une prévision n'est jamais parfaite. Dans les automatisations, prévoyez un
repli quand les capteurs sont indisponibles. Pour les décisions à court terme,
préférez les mesures en temps réel, comme l'injection sur le réseau.

## Comparer les prévisions chez vous

### En direct, à partir de maintenant

Ajoutez le contrôle quotidien à la génération du package :

```bash
python tools/generate_package.py ... \
    --actual-entity sensor.solar_energy_today \
    --compare Solcast=sensor.solcast_pv_forecast_forecast_today
```

**`--actual-entity`** est un capteur de l'énergie photovoltaïque réelle du
jour, en kWh, remis à zéro à minuit. Un `utility_meter` à cycle quotidien sur
votre compteur de production convient.

Chaque jour, le package enregistre les prévisions à 00:05 et à 06:30, puis la
production réelle et l'écart de chaque source à 23:55.

### Sur l'historique

```bash
python tools/benchmark.py --csv history.csv --entity sensor.pv_power \
    --latitude 45.76 --longitude 4.84 --array kwp=3,tilt=30,azimuth=180
```

Le fichier CSV s'obtient avec **Télécharger les données**, sur la page
Historique de Home Assistant, pour votre capteur de puissance photovoltaïque.
Voir le [guide du banc d'essai](docs/benchmark.md), en anglais.

Avec l'intégration et sa correction automatique, rejouez les méthodes apprises
sur votre propre historique, avec le même code que l'intégration :

```bash
export HA_TOKEN=...   # jeton d'accès longue durée
python tools/replay.py --ha http://homeassistant.local:8123 --days 30
```

## Référence des options

| Option | Valeur par défaut | Description |
|---|---|---|
| `--latitude`, `--longitude` | obligatoire | emplacement |
| `--array kwp=,tilt=,azimuth=` | `kwp=3,tilt=30,azimuth=180` | un par pan de toit, azimut de boussole |
| `--inverter-kw` | aucune | limite de sortie de l'onduleur en kW (écrêtage) |
| `--system-efficiency` | 0,98 | salissure, câblage, dispersion des modules |
| `--inverter-efficiency` | 0,96 | rendement de l'onduleur |
| `--temp-coefficient` | −0,004 | variation de puissance par °C au-dessus de 25 °C |
| `--cell-heating` | 0,03 | échauffement des cellules en °C par W/m² |
| `--shading` | aucun | facteurs par heure locale, par ex. `8=0.7,16=0.5,17=0.4` |
| `--model` | `meteofrance_arome_france` | tout modèle d'Open-Meteo |
| `--forecast-days` | 2 | 2 pour AROME ; jusqu'à 7 avec `meteofrance_seamless` |
| `--scan-interval` | 900 | secondes entre deux appels (600 au minimum) |
| `--lang` | `en` | noms d'entités en anglais (`en`) ou en français (`fr`) |
| `--title` | selon la langue | début du nom des entités |
| `--actual-entity` | aucune | active le contrôle quotidien |
| `--compare LABEL=entité` | aucune | autres prévisions à contrôler (option répétable) |
| `--morning-time` | `06:30:00` | heure de l'instantané du matin |
| `--output` | sortie standard | fichier à écrire |

## Questions fréquentes

**Existe-t-il une alternative gratuite à Solcast pour Home Assistant ?** Oui,
cette intégration en est une : ni compte, ni clé d'API. Son attribut
`detailedForecast` a le format de Solcast : le plus souvent, il suffit de changer
l'entité dans vos modèles.

**Comment tient-elle compte de l'ombre des arbres ou des bâtiments ?** Cochez
**Correction automatique** et choisissez votre capteur de production. La
prévision apprend alors, heure par heure, ce que votre toit produit vraiment.

**En combien de temps apprend-elle mon toit ?** Les premières corrections
arrivent après 3 jours de données, le modèle physique après 7 et l'apprentissage
automatique après 21. Si Home Assistant a déjà l'historique de votre capteur de
production, il est utilisé tout de suite.

**Mes données quittent-elles la maison ?** Pas votre production :
l'apprentissage se fait dans Home Assistant. Open-Meteo reçoit l'emplacement et
l'orientation des panneaux, nécessaires au calcul de la météo.

**Les capteurs restent indisponibles.**
- Vérifiez que Home Assistant a bien été redémarré, et pas seulement
  rechargé, après l'ajout du premier capteur `rest`.
- Cherchez les erreurs `rest` dans le journal.
- Ouvrez l'URL `resource` dans un navigateur : elle doit renvoyer du JSON
  contenant un bloc `minutely_15`.

**La prévision est toujours trop haute.**
- Comparez la puissance crête et la limite de l'onduleur avec votre
  installation.
- Lancez le banc d'essai : le facteur d'échelle calé montre l'écart
  systématique.
- Un écart concentré le matin ou en fin d'après-midi vient d'un ombrage :
  utilisez `--shading`.

**La courbe est décalée dans le temps.** Le plus souvent, c'est le signe de
l'azimut : voir le [tableau des conventions](docs/how-it-works.md#azimuth-conventions).

**Peut-elle alimenter la prévision du tableau de bord Énergie ?** Oui, avec
l'intégration (voir l'installation). Le package YAML ne le peut pas : cette
courbe n'accepte que les intégrations.

**Intégration ou package ?** L'intégration pour un réglage dans l'interface,
le tableau de bord Énergie et la résistance aux pannes de l'API. Le package
pour une installation sans intégration personnalisée, ou pour modifier les
modèles Jinja.

**Peut-on l'utiliser hors de France ?** Oui, avec un autre modèle :
`--model best_match`, `icon_d2`, `knmi_harmonie_arome_europe`... Le banc
d'essai aide à choisir.

**Y a-t-il des prévisions P10 et P90 ?** Non, car AROME est un modèle
déterministe.

## Sources des données et conditions d'utilisation

- **Données météo** : [Open-Meteo.com](https://open-meteo.com/), sous licence
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.fr). L'API
  gratuite est réservée à un usage non commercial, dans la limite de
  10 000 appels par jour. Le package en fait 96 par pan de toit, l'intégration
  quelques centaines avec l'apprentissage.
- **Modèles AROME et ARPEGE** : [Météo-France](https://meteofrance.com/),
  données ouvertes sous Licence Ouverte Etalab 2.0.

Ce projet n'est affilié ni à Open-Meteo, ni à Météo-France, ni à Solcast.

## Projet associé

[Solar surplus climate control](https://github.com/MariusTechLab/solar-surplus-climate-control)
est un blueprint qui pilote une climatisation réversible sur le surplus
photovoltaïque. Son pré-refroidissement peut s'appuyer sur une prévision de
production restante, comme `sensor.pv_forecast_arome_remaining_today`.

## Contribuer

Les résultats d'autres toits et d'autres régions sont la contribution la plus
utile : après deux semaines,
[partagez vos scores](https://github.com/MariusTechLab/arome-solar-forecast/issues/new?template=results.yml).
Ne publiez jamais la réponse de `get_history` : elle contient votre position. Si
la prévision vous est utile, une étoile sur GitHub aide les autres à la trouver.

## Développement

```bash
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
python tools/validate_repo.py
```

Après une modification du générateur, régénérez le package de référence avec
la commande indiquée dans [CHANGELOG.md](CHANGELOG.md). Un test vérifie qu'il
est à jour.

## Licence

[MIT](LICENSE)
