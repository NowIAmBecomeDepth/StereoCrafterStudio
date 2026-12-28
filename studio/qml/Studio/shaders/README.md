Shaders compiled for Qt Quick's ShaderEffect (Qt 6 needs the .qsb, not the source).

Always pass -c (2026-12-10): it stores Direct3D bytecode (DXBC, made by fxc) instead of HLSL source. Without it
Qt compiles the HLSL on every new window's first frame -- liquid_backdrop alone took 7.2 s, a white console window
for ~8 s on each Open Console. -c needs fxc.exe on PATH: the Windows SDK's, e.g.
    set PATH=C:\Program Files (x86)\Windows Kits\10\bin\10.0.26100.0\x64;%PATH%
test_shader_packs checks that every .qsb here carries DXBC.

relief.frag -> relief.frag.qsb: Auto Mode's Convergence popup (AutoConvertMode.qml, studio/autoconvert/relief.py).
After changing relief.frag, compile it again from the repo root:

    .venv\Scripts\pyside6-qsb.exe -c --glsl "100es,120,150" --hlsl 50 --msl 12 -o studio/qml/Studio/shaders/relief.frag.qsb studio/qml/Studio/shaders/relief.frag

The offscreen checks run Qt's software renderer, which draws no ShaderEffect: the shader shows only in a real window.

liquid_glass.frag -> liquid_glass.frag.qsb and liquid_backdrop.frag -> liquid_backdrop.frag.qsb: Liquid Glass
(theme popout; LiquidGlass.qml and Main.qml's backdrop; prototyped in prototypes/liquid_glass_lab). Compile:

    .venv\Scripts\pyside6-qsb.exe -c --glsl "100es,120,150" --hlsl 50 --msl 12 -o studio/qml/Studio/shaders/liquid_glass.frag.qsb studio/qml/Studio/shaders/liquid_glass.frag
    .venv\Scripts\pyside6-qsb.exe -c --glsl "100es,120,150" --hlsl 50 --msl 12 -o studio/qml/Studio/shaders/liquid_backdrop.frag.qsb studio/qml/Studio/shaders/liquid_backdrop.frag

frost_band.frag -> frost_band.frag.qsb: FrostBand.qml, the soft frosted band behind each tab row under Liquid Glass.
Compile:

    .venv\Scripts\pyside6-qsb.exe -c --glsl "100es,120,150" --hlsl 50 --msl 12 -o studio/qml/Studio/shaders/frost_band.frag.qsb studio/qml/Studio/shaders/frost_band.frag

poster_glass.frag -> poster_glass.frag.qsb: the clear, lightly scratched glass over the project list's posters
under Liquid Glass (ProjectPicker.qml). Compile:

    .venv\Scripts\pyside6-qsb.exe -c --glsl "100es,120,150" --hlsl 50 --msl 12 -o studio/qml/Studio/shaders/poster_glass.frag.qsb studio/qml/Studio/shaders/poster_glass.frag

text_veil.frag -> text_veil.frag.qsb: TextVeil.qml, the text backing on Inpainting V2's Parameters (2026-12-11): the
glass's own bend and colour steps (liquid_glass.frag's) on the blurred backdrop, under one text. Compile:

    .venv\Scripts\pyside6-qsb.exe -c --glsl "100es,120,150" --hlsl 50 --msl 12 -o studio/qml/Studio/shaders/text_veil.frag.qsb studio/qml/Studio/shaders/text_veil.frag

parallax.frag -> parallax.frag.qsb: Auto Mode's setup backdrop in 3D (AutoConvertMode.qml's Parallax, depths from
studio/autoconvert/parallax.py; 2026-12-14). Compile it again from the repo root:

    .venv\Scripts\pyside6-qsb.exe -c --glsl "100es,120,150" --hlsl 50 --msl 12 -o studio/qml/Studio/shaders/parallax.frag.qsb studio/qml/Studio/shaders/parallax.frag
