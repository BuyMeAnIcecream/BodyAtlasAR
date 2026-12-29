# Body Atlas AR

A brain scan turned into a 3D model that you place in your room with AR. Fade out the skin, then the brain, and you reach the tumor.

I made it in December 2020. [Watch the video on LinkedIn](https://lnkd.in/p/g97JYWZu).

<p>
  <img src="docs/ar-brain.jpg" width="49%" alt="A brain model standing on a wooden table in a room, seen through a phone's camera">
  <img src="docs/ar-tumor.jpg" width="49%" alt="The same brain made see-through, with the tumor showing inside it">
</p>

The [web version](#the-web-version) on an iPhone: the brain solid, then see-through with the tumor showing.

## What it does

- Finds a surface with the phone's camera and places the head on it
- Sliders fade the skin and the brain, so you can see what's underneath
- Sliders turn and resize the model

The fading uses dithered materials instead of real transparency. It looks rougher, but it's much easier on a phone.

## How I made it

1. Opened an MRI scan in [3D Slicer](https://www.slicer.org/), went through most of the slices and marked the head, brain and tumor by hand, with help from the smart brush
2. Made a 3D model from each of the three
3. Cleaned the models up in [Blender](https://www.blender.org/)
4. Built the app in Unreal Engine 4, starting from Epic's Handheld AR template

## Opening it

You need Unreal Engine 4.25. Open `BodyAtlasAR.uproject`; there is no C++ to build. It runs on Android phones with ARCore and on iPhones with ARKit. For an iPhone, choose your own signing certificate and provisioning profile in Project Settings → Platforms → iOS.

## The web version

[`web/`](web) is the same idea without Unreal: a page with the head in 3D that you open in a browser, with no app to install.

- On any device: turn the head, fade the skin and the brain
- On an iPhone: "See it in your room" opens Apple's AR viewer. Buttons in front of the head make the skin and brain solid, see-through or off. Tapping the head works too, and tapping the tumor brings both back
- On an Android phone with ARCore: AR in Chrome, with sliders for skin, brain, turn and size

Its models are new. A script rebuilds them from the scan, by brightness and by the shape of the folds, so they won't match my hand-marked ones exactly. The scan stops at the top of the head, so the last centimeter there is rounded off by the script.

```bash
cd web
npm install
npm run build            # main.js -> app.js
python3 tools/serve.py   # then open http://localhost:8766
```

To rebuild the models, see the notes at the top of `web/tools/build_models.py` and `web/tools/pack_models.py`, then run `npm run models`.

## The scan

The scan is `MRBrainTumor1`, one of the samples that come with 3D Slicer. It's an MRI, not a CT, although I called it a CT when I first posted about it.

To get it, open 3D Slicer's Sample Data module and choose MRBrainTumor1, or [download the file](https://github.com/Slicer/SlicerTestingData/releases/download/SHA256/998cb522173839c78657f4bc0ea907cea09fd04e44601f17c82ea27927937b95) (5 MB) and rename it to `MRBrainTumor1.nrrd`. The scan itself isn't in this repo.

The models, in the app and in `web/`, are made from it and fall under the 3D Slicer license, in [LICENSE-3D-Slicer.txt](LICENSE-3D-Slicer.txt).

This is a visualization project, not a medical tool.
