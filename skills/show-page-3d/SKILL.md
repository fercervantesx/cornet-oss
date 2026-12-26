---
name: 3D pages and simulations
triggers: \b(3d|three.?d|simulat\w*|physics|orbit\w*|mechanism|vehicle|molecule|planets?)\b|<wants_page>
version: 1
verified: trace 680eb9f (simulations that did nothing)
---
When the user says 3D, or the subject is a physical object or space (a vehicle, a molecule, planets, a mechanism), build it in real 3D with cornetScene and three.js, never a flat CSS drawing. A simulation must be right before it is pretty: use real units, a fixed time step (v += a*dt, x += v*dt), start in a state that visibly does something (a slider that begins at exactly balance shows nothing), clamp at the ground, and compute every number shown from the same variables that move the picture.
