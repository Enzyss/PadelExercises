# Fiche da poker stampate in 3D

Prima fiche del set: **10 €**, bordo rosso con spot bianchi.

| | Valore |
|---|---|
| Diametro × spessore | 40 × 3,3 mm (standard professionale) |
| Peso | circa 11 g con rondella Ø30, circa 12 g con rondella Ø32 |
| Struttura | corpo colorato + spot sul bordo (2 colori), rondella in acciaio annegata, adesivo stampato sopra e sotto |

## File

- `fiche.scad`: modello parametrico (misure, rondella, spot).
- `stl/fiche-10-corpo.stl` e `stl/fiche-10-spot.stl`: le due parti da caricare insieme come oggetto unico.
- `etichette.py`: genera il foglio A4 di adesivi (40 etichette = 20 fiche).
- `etichette/etichette-10.pdf`: il foglio pronto da stampare.
- `build.sh`: rigenera tutto, ad esempio `./build.sh 10`.

## Cosa comprare

1. **Rondelle da carrozzeria (maggiorate) M8, 8,4 × 30 × 1,5 mm**, acciaio zincato, in confezioni da 100.
   - Ne serve una per fiche.
   - Se trovi le 8 × 32 × 1,5 la fiche arriva a circa 12 g: in quel caso cambia `rond_d = 32`.
   - Prima di stampare misura le rondelle col calibro e, se servono, aggiorna `rond_d` e `rond_sp`.
2. **Carta adesiva vinilica lucida A4**, adatta alla tua stampante (inkjet o laser).
   - Facoltativo: **film trasparente adesivo** per laminare il foglio. Protegge la stampa da graffi e sudore.
3. **Fustella circolare da 32 mm** (1¼", del tipo usato per lo scrapbooking) per ritagliare gli adesivi.
4. **Filamento**: PLA o PETG, rosso e bianco. Servono circa 3,4 g di plastica per fiche.
5. **Calibro digitale**, se non ce l'hai già.

## Come si stampa

Impostazioni dello slicer:
- Altezza layer **0,15 mm**, primo layer compreso, così la fiche è esattamente di 22 layer.
- **Riempimento 100%**: serve per il peso e la rigidità.
- Le due parti vanno caricate come oggetto unico: corpo in rosso, spot in bianco.
- Con AMS/MMU riempi il piatto. I cambi colore sono pochi per layer, quindi più fiche stampi insieme, meno filamento sprechi.

**Pausa per la rondella:** la tasca si chiude a **Z = 2,40 mm**. La pausa va messa all'inizio del layer successivo (**Z = 2,55**, il layer 17).
- Bambu/Orca: nell'anteprima porta lo slider al layer 17, tasto destro e "Aggiungi pausa".
- PrusaSlicer: icona "+" sullo slider a 2,55 mm e "Aggiungi pausa".

Quando la stampa si ferma:
1. Infila la rondella sul perno centrale. Il perno la tiene centrata.
2. Premila bene in piano. Non deve sporgere dalla tasca.
3. Riprendi la stampa. Il layer successivo copre la rondella.

## Etichette

1. Stampa `etichette/etichette-10.pdf` al **100% (dimensioni effettive)**, non "adatta alla pagina". Controlla col righello che la riga in alto misuri 50 mm.
2. Lamina il foglio, se hai il film trasparente.
3. Ritaglia con la fustella da 32 mm, seguendo il cerchio grigio.
4. Incolla un adesivo per faccia nell'incavo. L'incavo è largo 32,4 mm e profondo 0,3 mm.

Le grafiche sono originali: valore, colori, stelle e archi decorativi. Non riproducono banconote o monete reali.
