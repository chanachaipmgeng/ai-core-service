# YOLO vs RF-DETR benchmark

Answers one question: is RF-DETR (Apache-2.0) accurate and fast enough on safety helmets to
replace YOLO, or is an Ultralytics Enterprise licence the better route? Ultralytics is
AGPL-3.0 otherwise.

Both engines train on the same images and are scored by the same code (`pycocotools`, batch 1,
timer around preprocessing + inference + postprocessing). Neither library's own validation
numbers are used.

## Data

[Hardhat, Harvard Dataverse](https://doi.org/10.7910/DVN/7CBGOS): 7,063 images in Pascal VOC
format, published as CC0 1.0. Classes used: `helmet`, `head` (no helmet).

- **Do not ship weights trained on it.** Many photos carry watermarks of news agencies and photo
  sites, so the uploader probably could not grant CC0 on them. Use it only to compare engines,
  then delete the weights. Product models need images with a clear source.
- There is no vest class, no forklift, and no Thai site. The result chooses an engine; it does not
  replace testing on real factory cameras.

## Run

Needs an NVIDIA GPU. Use a separate virtualenv: these packages are not service dependencies.

```bash
pip install ultralytics==8.4.253 "rfdetr[train]==1.13.2" pycocotools
curl -L -o Hardhat.rar https://dataverse.harvard.edu/api/access/datafile/3344658
mkdir voc && tar -xf Hardhat.rar -C voc   # Windows tar and bsdtar read .rar; GNU tar does not

python bench.py prepare --voc voc --out data --classes helmet head
python bench.py train --engine yolo --weights yolov8n.pt --data data --out runs/yolo
python bench.py train --engine rfdetr --size nano --data data --out runs/rfdetr
python bench.py eval --engine yolo --weights runs/yolo/best.pt --data data --out yolo.json
python bench.py eval --engine rfdetr --size nano --weights runs/rfdetr/best.pth --data data --out rfdetr.json
```

Install the CUDA build of torch first if `torch.cuda.is_available()` is false. Lower `--batch` if
the GPU runs out of memory; RF-DETR accumulates gradients back to an effective batch of 16.

## Reading the result

- `AP50.head` matters most: a missed bare head is a missed alert.
- RF-DETR needs enough epochs. Its class head starts from COCO rows, so `helmet` scores 0 after one
  short epoch while `head` does not. Check that the curve has flattened before comparing.
- Latency is plain PyTorch for both. ONNX, TensorRT or Triton will change both numbers.
- Compare latency only between runs on the same device with nothing else using it.
- `yolov8n` at 640 px and RF-DETR nano at 384 px are each engine's smallest default. For a closer
  match on size, also run `yolov8s.pt` and `--size small`.
