SET_KINEMATIC_POSITION X=150 Y=150 Z=10
G90
G4 P100
G1 X150 Y60 F6000
G1 X150 Y250 F5700
G1 X150 Y60 F5700
G1 X60 Y60 F6000
G1 X240 Y240 F5700
G1 X60 Y240 F5700
G1 X240 Y60 F18000
G1 X150 Y150 F3000
M400
; Klipper batch mode may exit before the serial output is fully
; written; a final dwell keeps the last moves in the output file
G4 P3000
M400
