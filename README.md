# Body Atlas AR

A brain scan turned into a 3D model that you place in your room with AR. Fade out the skin, then the brain, and you reach the tumor.

I made it in December 2020. [Watch the video on LinkedIn](https://lnkd.in/p/g97JYWZu).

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

## The scan

The scan is `MRBrainTumor1`, one of the samples that come with 3D Slicer. It's an MRI, not a CT, although I called it a CT when I first posted about it.

To get it, open 3D Slicer's Sample Data module and choose MRBrainTumor1, or [download the file](https://github.com/Slicer/SlicerTestingData/releases/download/SHA256/998cb522173839c78657f4bc0ea907cea09fd04e44601f17c82ea27927937b95) (5 MB) and rename it to `MRBrainTumor1.nrrd`. The scan itself isn't in this repo.

The three models are made from it and fall under the 3D Slicer license, in [LICENSE-3D-Slicer.txt](LICENSE-3D-Slicer.txt).

This is a visualization project, not a medical tool.
