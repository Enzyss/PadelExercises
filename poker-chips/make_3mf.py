#!/usr/bin/env python3
"""Crea un progetto .3mf per Bambu Studio (X1 Carbon + AMS) dalle due parti STL.

Uso:  python3 make_3mf.py 10      -> 3mf/fiche-10-X1C.3mf

Dentro il progetto:
  - corpo (filamento 1) + spot (filamento 2) come UN oggetto multi-parte
  - impostazioni oggetto: layer 0,155 mm, riempimento 100%
  - pausa automatica (M400 U1) prima del layer a Z = 2,68 per la rondella
Stampante, piatto e profili filamento restano quelli che hai in Bambu Studio
(profilo processo consigliato: "0.20mm Standard @BBL X1C", primo layer 0,20).
"""
import os, sys, zipfile
import numpy as np
import trimesh

VERSIONE_APP = "BambuStudio-02.00.00.00"
CENTRO_PIATTO = (128.0, 128.0)       # X1C: piatto 256 x 256
LAYER = "0.155"
Z_PAUSA = 2.68                       # = top del primo layer sopra la tasca


def mesh_xml(path):
    m = trimesh.load(path, force="mesh")
    m.merge_vertices()
    v = "\n".join(f'     <vertex x="{x:.5f}" y="{y:.5f}" z="{z:.5f}"/>' for x, y, z in m.vertices)
    t = "\n".join(f'     <triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in m.faces)
    return f"   <mesh>\n    <vertices>\n{v}\n    </vertices>\n    <triangles>\n{t}\n    </triangles>\n   </mesh>\n", len(m.faces)


def main(valore):
    corpo, n_corpo = mesh_xml(f"stl/fiche-{valore}-corpo.stl")
    spot, n_spot = mesh_xml(f"stl/fiche-{valore}-spot.stl")
    nome = f"Fiche {valore} EUR"
    cx, cy = CENTRO_PIATTO

    model = f"""<?xml version="1.0" encoding="UTF-8"?>
<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">
 <metadata name="Application">{VERSIONE_APP}</metadata>
 <metadata name="BambuStudio:3mfVersion">1</metadata>
 <metadata name="Title">{nome}</metadata>
 <resources>
  <object id="1" type="model">
{corpo}  </object>
  <object id="2" type="model">
{spot}  </object>
  <object id="3" type="model">
   <components>
    <component objectid="1"/>
    <component objectid="2"/>
   </components>
  </object>
 </resources>
 <build>
  <item objectid="3" transform="1 0 0 0 1 0 0 0 1 {cx} {cy} 0" printable="1"/>
 </build>
</model>
"""

    ident = "1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"
    config = f"""<?xml version="1.0" encoding="UTF-8"?>
<config>
  <object id="3">
    <metadata key="name" value="{nome}"/>
    <metadata key="extruder" value="1"/>
    <metadata key="layer_height" value="{LAYER}"/>
    <metadata key="sparse_infill_density" value="100%"/>
    <metadata face_count="{n_corpo + n_spot}"/>
    <part id="1" subtype="normal_part">
      <metadata key="name" value="corpo"/>
      <metadata key="matrix" value="{ident}"/>
      <metadata key="extruder" value="1"/>
      <mesh_stat face_count="{n_corpo}" edges_fixed="0" degenerate_facets="0" facets_removed="0" facets_reversed="0" backwards_edges="0"/>
    </part>
    <part id="2" subtype="normal_part">
      <metadata key="name" value="spot"/>
      <metadata key="matrix" value="{ident}"/>
      <metadata key="extruder" value="2"/>
      <mesh_stat face_count="{n_spot}" edges_fixed="0" degenerate_facets="0" facets_removed="0" facets_reversed="0" backwards_edges="0"/>
    </part>
  </object>
  <plate>
    <metadata key="plater_id" value="1"/>
    <metadata key="plater_name" value=""/>
    <metadata key="locked" value="false"/>
    <model_instance>
      <metadata key="object_id" value="3"/>
      <metadata key="instance_id" value="0"/>
      <metadata key="identify_id" value="1"/>
    </model_instance>
  </plate>
</config>
"""

    pausa = f"""<?xml version="1.0" encoding="utf-8"?>
<custom_gcodes_per_layer>
<plate>
<plate_info id="1"/>
<layer top_z="{Z_PAUSA}" type="1" extruder="1" color="" extra="Inserisci la rondella" gcode="M400 U1"/>
<mode value="MultiAsSingle"/>
</plate>
</custom_gcodes_per_layer>
"""

    content_types = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
 <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
 <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
 <Default Extension="png" ContentType="image/png"/>
</Types>
"""
    rels = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
 <Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
</Relationships>
"""

    os.makedirs("3mf", exist_ok=True)
    out = f"3mf/fiche-{valore}-X1C.3mf"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", model)
        z.writestr("Metadata/model_settings.config", config)
        z.writestr("Metadata/custom_gcode_per_layer.xml", pausa)
    print(out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "10")
