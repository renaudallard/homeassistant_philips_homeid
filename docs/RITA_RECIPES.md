# Rita recipe blobs (RitaBrewCommand)

Mapped on an EP8757/20 (host firmware 3.2.94, NCP 1.7.0) through the cloud
relay. Each field was found by changing one setting of a recipe in the HomeID
app, saving it, and diffing the `rcpN` value the machine then reported on the
`Recipes_p1` port. The field names are those of the app's `RitaBrewCommand`
protobuf message. The result was checked by building blobs from scratch and
sending them with `REMOTE_BREW_CUSTOM`: an espresso and a cappuccino both
brewed.

## Fields

All fields are varints. Zero values are left out (proto3), so a field that is
missing means 0.

| Tag | Name | Values |
|---|---|---|
| 1 | recipeId | the drink id for a drink added to a profile unchanged; 401 and up for recipes created in the app |
| 2 | recipeBookId (catalog `drinkID`) | 2 Espresso, 4 Espresso Lungo, 5 Espresso Doppio, 8 Americano, 14 Cappuccino, 21 Hot Water, 54 Babyccino |
| 3 | coffeeMl | coffee volume in mL, per portion (see below) |
| 4 | aroma | strength 1-7; 0 (absent) for pre-ground coffee; 255 when the drink has no strength |
| 5 | milkMl | milk volume in mL |
| 6 | temperature | 0 low, 1 medium, 2 high; 255 when the drink has no temperature |
| 7 | waterMl | water volume in mL |
| 8 | numBev | 0 normal, 1 double cup, 2 extra shot (the app sets strength to 7 with it) |
| 9 | taste (catalog `taste`) | 0 DELICATE, 1 BALANCED, 2 FULL_BODY; 255 when the drink has none |
| 10 | brs_type | the drink's brewing sequence, from the catalog's `BrsDrinkType` (table below) |

### Field 10: brewing sequence

The machine refuses a blob for a drink with milk or water when field 10 is
missing: the brew command is acknowledged, then the `Status` port reports
`CtrlStatus 50` (non_existent_or_invalid_recipe) for its `SesOwnId`. The same
Cappuccino blob with field 10 set brewed. Espresso and Lungo need no field 10
because their sequence, `RCPU_RECIPE_COFFEE`, is 0.

The catalog gives the sequence by name in `BrsDrinkType`. The numbers are:

| BrsDrinkType | Value | Seen on |
|---|---|---|
| RCPU_RECIPE_COFFEE | 0 | Espresso, Espresso Lungo |
| RCPU_RECIPE_2COFFEE | 1 | Espresso Doppio |
| RCPU_RECIPE_WATER | 64 | Hot Water |
| RCPU_RECIPE_COFFEE_WATER | 76 | Americano |
| RCPU_RECIPE_MILK | 128 | Babyccino |
| RCPU_RECIPE_MILK_COFFEE | 166 | Cappuccino |

`rita_custom_brew.BRS_DRINK_TYPES` holds the full list of sequence names. A
name not in it is sent as 255.

### Two-portion drinks

For two-portion sequences (`RCPU_RECIPE_2COFFEE` and the others in
`rita_custom_brew.TWO_PORTION_BRS_TYPES`) the catalog lists coffee volumes per portion; Espresso Doppio lists 20-100 mL
with a default of 40. The app shows and takes twice that (40-200 mL, default
80) and stores half in field 3. `brew_custom` does the same: `coffee_ml` is
the total, as in the app.

## Examples

| Blob | Decoded |
|---|---|
| `CAIQAhgoIAUwAkgC` | Espresso, 40 mL, strength 5, high, full body. Brewed with REMOTE_BREW_CUSTOM. |
| `CA4QDhgoIAMoeDABSAJQpgE=` | Cappuccino added unchanged: 40 mL coffee, 120 mL milk, strength 3, medium, full body, brs_type 166. Brewed with REMOTE_BREW_CUSTOM. |
| `CAUQBRgoIAMwAUgCUAE=` | Espresso Doppio added unchanged: 2 x 40 mL, strength 3, medium, full body, brs_type 1 |
| `CDYQNiD/ASh4MP8BSP8BUIAB` | Babyccino added unchanged: 120 mL milk, strength/temperature/taste 255, brs_type 128 |
| `CJEDEAIYKDACSAI=` | Recipe 401 based on Espresso: 40 mL, pre-ground (no strength), high, full body |

## Defaults and allowed values

The cloud capabilities catalog
(`GET /api/da/device/{id}/capabilities?proposition=EP8757&version={hostFw}`)
lists, per drink, `coffeeVolumeValuesMl`, `milkVolumeValuesMl`,
`waterVolumeValuesMl`, `strengthValues`, `temperatureValues` with their
defaults, `taste`, `BrsDrinkType`, and whether extra shot, double cup and
pre-ground are editable. Its defaults are exactly what a drink added unchanged
stores (Espresso: 40 mL, strength 4, MEDIUM). A list that is `null` is a
setting the drink does not have, which is where the 255 values above come
from.

## Brewing a blob

```json
{"cn": "setPort", "data": {"portName": "Control", "properties": {
  "CtrlCmd": 2, "SesOwnId": <random>, "Profile_id": <profileId>,
  "RcpBinData": "CAIQAhgoIAUwAkgC"}}}
```

The blob does not need to be saved in the profile. `Profile_id` is tag 1 of
an existing profile blob.

The reply to `setPort` (status 0) only says the command arrived. Whether the
machine accepts the drink shows on the `Status` port, under the `SesOwnId`
that was sent:

- `CtrlStatus 2` (no_error) with `McState 1` / `McStatus 1`: brewing, until
  the drink is done (`McStatus 4`).
- Any other code except 1 (notification): refused, for example `CtrlStatus 50`
  for a blob the machine does not take.

`brew_custom` waits up to 8 seconds for this verdict. It raises an error when
the machine refuses the drink, and returns normally when the drink is brewing
or no verdict arrived in time (logged as a warning).
