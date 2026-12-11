# Priority selector images

PNG assets are crops of saved game screenshots, approved in the original-game-icons-preview.png review. Runtime reads packaged images, not the source screenshots.

- `types/physical.png`: `artifacts/gui-paused/maze-55243118f37d.png`, rectangle (175, 103, 319, 146).
- `types/energy.png`: `artifacts/maze/live-calibration/shop-equipment.png`, rectangle (328, 103, 472, 146).
- `types/agile.png`: same source, rectangle (481, 103, 625, 146).
- `i/*.png`, `ii/*.png`: `artifacts/maze/live-calibration/shop-daily-skill-1.png` and `shop-daily-skill-2.png`. Crop 100 x 100 pixels from x=211+522*column, y=172+131*row. Rows contain aggressive/smart, shy/cute, comical/clever.
- `routes/event.png`: `artifacts/maze/live-calibration/second-route.png`, rectangle (362, 266, 562, 388).
- `routes/battle.png`: same source, rectangle (938, 160, 1235, 345).
- `routes/rest.png`: `artifacts/maze/area-040-five-rounds-20261129-151535/00043-wait.png`, rectangle (362, 266, 562, 388).
- `routes/risky.png`: same source, rectangle (938, 160, 1235, 345).

Route crops are resized to 160 x 96. Coordinates are left/top/right/bottom with exclusive right and bottom edges. Selection backgrounds, Chinese labels and rank numbers remain Qt controls; these crops do not set priority order.
