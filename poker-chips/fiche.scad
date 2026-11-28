// =============================================================
//  Fiche da poker professionale - modello parametrico
//  40 mm x 3,3 mm, ~11,5 g con rondella in acciaio annegata
// -------------------------------------------------------------
//  Export (vedi anche build.sh):
//    openscad -D 'parte="corpo"' -o corpo.stl fiche.scad
//    openscad -D 'parte="spot"'  -o spot.stl  fiche.scad
//  Nello slicer importa i due STL come UN oggetto multi-parte
//  (Bambu/Orca: seleziona entrambi -> "Carica come oggetto unico").
// =============================================================

/* [Parte da esportare] */
parte = "tutto";            // "corpo" | "spot" | "tutto"

/* [Fiche] */
// Quote Z allineate agli strati Bambu X1C: primo layer 0,20 + layer 0,155
// -> 0,20 / 0,355 / 0,51 / 0,665 / 0,82 ... 2,525 / 2,68 ... 3,145 / 3,30
D            = 40.0;        // diametro
H            = 3.30;        // spessore (= 1 + 20 layer)
smusso       = 0.30;        // smusso dei bordi (sensazione al tatto)

/* [Etichetta (adesivo stampato sopra e sotto)] */
etich_d      = 32.4;        // incavo per adesivo da 32 mm
etich_prof   = 0.31;        // profondita' incavo (2 layer)

/* [Peso: rondella in acciaio] */
rond_d       = 30.0;        // diametro esterno rondella (MISURALA col calibro)
rond_foro    = 8.4;         // foro rondella
rond_sp      = 1.50;        // spessore rondella
gioco_d      = 0.50;        // gioco sul diametro
gioco_sp     = 0.205;       // gioco sullo spessore (tasca 1,705 = 11 layer)
z_tasca      = 0.82;        // fondo tasca (bordo layer 5)

/* [Spot sul bordo] */
n_spot       = 8;           // gruppi di strisce
strisce      = 3;           // strisce per gruppo
striscia_l   = 1.0;         // larghezza striscia
striscia_gap = 0.7;         // distanza tra strisce
spot_r_in    = 16.6;        // da dove partono verso l'esterno

$fn = 160;

// ---------- quote derivate ----------
tasca_d   = rond_d + gioco_d;
tasca_h   = rond_sp + gioco_sp;
z_pausa   = z_tasca + tasca_h;           // la tasca si chiude qui
perno_d   = rond_foro - 0.4;             // centra la rondella

echo(str(">>> La tasca si chiude a Z = ", z_pausa,
         " mm: PAUSA prima del layer successivo (Z = ", z_pausa + 0.155, ")"));

// ---------- geometria ----------
module disco_smussato() {
    hull() {
        translate([0,0,smusso]) cylinder(d=D, h=H-2*smusso);
        cylinder(d=D-2*smusso, h=H);
    }
}

module spot_grezzi() {
    larg_gruppo = strisce*striscia_l + (strisce-1)*striscia_gap;
    for (i = [0:n_spot-1])
        rotate([0,0,i*360/n_spot])
            for (s = [0:strisce-1])
                translate([spot_r_in,
                           -larg_gruppo/2 + s*(striscia_l+striscia_gap),
                           -1])
                    cube([D, striscia_l, H+2]);
}

module spot() {
    intersection() { disco_smussato(); spot_grezzi(); }
}

module corpo() {
    difference() {
        disco_smussato();
        spot_grezzi();
        // incavi etichette
        translate([0,0,-1])            cylinder(d=etich_d, h=1+etich_prof);
        translate([0,0,H-etich_prof])  cylinder(d=etich_d, h=1);
        // tasca rondella (con perno centrale per centrarla)
        difference() {
            translate([0,0,z_tasca]) cylinder(d=tasca_d, h=tasca_h);
            translate([0,0,z_tasca-0.01]) cylinder(d=perno_d, h=tasca_h+0.02);
        }
    }
}

if (parte == "corpo") corpo();
else if (parte == "spot") spot();
else {
    color("#c8202a") corpo();
    color("white")   spot();
}
