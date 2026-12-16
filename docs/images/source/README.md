# README images

Sources for the pictures in `docs/images/`. The screenshots in `docs/screenshots/` are separate.

| File | Made by | What it shows |
|---|---|---|
| `../hero.png` | `render-images.js` from `hero.html` | Banner at the top of the README (1280 x 640, also fits GitHub's social preview) |
| `../mentor-example.png` | `render-images.js` from `mentor.html` | An example spring-boot-mentor answer about the demo shop. It is a written illustration, not a captured session |
| `../demo.gif` | `record-demo.js` | A scripted click-through of `examples/demo-shop-code-map.html` |

Both scripts need Node and Playwright; `record-demo.js` also needs ffmpeg. Run them from any folder:

```bash
node docs/images/source/render-images.js
node docs/images/source/record-demo.js
```

Rebuild the GIF after `examples/demo-shop-code-map.html` changes, and the banner after `01-system-map.png` or `04-flow-trace.png` change.
