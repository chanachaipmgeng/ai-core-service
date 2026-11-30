# งานที่เหลือ / Remaining work

สำหรับเครื่องโลคัล `d:\Project\AI\ai-core-service` หลังดึง `main` ล่าสุด  
For local work on `d:\Project\AI\ai-core-service` after pulling latest `main`.

ตรวจกับโค้ดบน `main` (OpenAPI 0.12.0). รายการด้านล่างคือสิ่งที่โค้ดยังไม่มี  
Checked against the code on `main` (OpenAPI 0.12.0). The items below are what the code still lacks.

ภาพของระบบที่รันอยู่: [`docs/system.md`](../system.md)  
What is running now: [`docs/system.md`](../system.md).

ลำดับ: ข้อ 1–3 ทำบน CPU ได้ ข้อ 4–7 ต้องมีเครื่อง NVIDIA  
Order: items 1–3 run on CPU. Items 4–7 need an NVIDIA machine.

## สิ่งที่มีบน main แล้ว / Already on main

อย่าสร้างซ้ำ / Do not rebuild these:

- Image OCR (PNG/JPEG, RapidOCR) และ scanned PDF (`pypdfium2` แล้ว RapidOCR)
- RAG ที่อยู่รอดหลังรีสตาร์ท เมื่อ `OPS_STORE_BACKEND` เป็น `fs` หรือ `postgres` (`rag_documents`, `rag_chunks`, embedding เป็น JSON)
- หน้าจอ console: Jobs, OCR, RAG, Streams, Guardrails, Adapters
- ชื่อตัดไป GPU ที่รอค่าอยู่แล้ว: `TRITON_URL`, `VLLM_URL`, `TGI_URL`, `LLM_MODEL_ID`

## ไม่อยู่ในแผนนี้ / Not in this plan

ของโปรดักต์ ไม่ย้ายเข้า repo นี้ / Stay in the product repos:

- แกลเลอรีเป็นแหล่งความจริง (enroll, 1:N, attendance) / galleries as the source of truth
- GraphRAG / Neo4j
- ROI และ PPE
- tenant RBAC / SSO

การลงทะเบียนสตรีมยังเป็น `ingest=false` จนกว่าข้อ 3 จะเสร็จ การเปิด URL ไม่ใช่การเพิ่มระบบกล้องหรือโซน ROI  
Stream registration stays `ingest=false` until item 3. Opening a URL is not a camera registry or an ROI zone.

---

## เริ่มได้โดยไม่ใช้ GPU / Start without a GPU

### 1. ตัวแก้ป้ายภายนอก / External annotate editor

**ทำอะไร / What to build.** ทางไปกลับไปยังตัวแก้ป้ายภายนอก (เช่น CVAT หรือ Label Studio): ส่งชุดข้อมูลที่ stage แล้วออกไป และรับ zip ที่ติดป้ายกลับมาเป็น `datasetUri` เส้นเดิม ไม่สร้างตัวแก้ป้ายใน core และไม่ทำคลังเวอร์ชันหรือ RBAC

A round trip to an external editor (CVAT or Label Studio): send a staged dataset out, and accept the labeled zip back as the same `datasetUri`. Do not build an editor, a version CMS, or RBAC inside core.

**ที่ไหน / Where.** `apps/registry/app/services/registry/datasets.py` (`POST /v1/datasets/stage` รับ zip อยู่แล้ว), `apps/registry/app/api/v1/datasets.py`, หน้า Train และ Datasets ใน `apps/console/src/panels/TrainPanel.tsx` และ `MediaPanel.tsx`. หน้า Train บอกอยู่แล้วว่าไม่มีตัวแก้ป้าย

**ค่าที่รออยู่ / Config already waiting.** `DATASET_STAGE_DIR`, `REGISTRY_DATA_DIR`, `REGISTRY_BACKEND=mock|fs|s3`. ยังไม่มี URL ของตัวแก้ป้ายใน `.env.example`

### 2. งานข้ามโปรเจกต์ / Cross-project workflows

**ทำอะไร / What to build.** งานหนึ่งบน BFF ที่กุญแจบริการ (`/v1/mgmt/*`) สั่งได้: คัดลอกแถวสื่อ, `datasetUri`, หรือเอกสาร RAG จาก `project_id` หนึ่งไปอีก `project_id` ที่ผู้ใช้ระบุ กุญแจของโปรเจกต์ยังเห็นเฉพาะของตัวเอง (โปรเจกต์อื่นได้ 404) ไม่ใส่ SSO

One BFF workflow the service key can run: copy a media row, a `datasetUri`, or a RAG document from one `project_id` to another the operator names. A project key still sees only its own rows (another project is 404). No SSO.

**ที่ไหน / Where.** `apps/mgmt/app/api/v1/ops.py`, `apps/mgmt/app/api/v1/media.py`, `apps/mgmt/app/services/rag_store.py`. วันนี้ทุกแถวกรองด้วย `project_id` และไม่มีเส้นทางคัดลอก

**ค่าที่รออยู่ / Config already waiting.** ไม่มีแฟล็กข้ามโปรเจกต์ กุญแจบริการคือ `CORE_API_KEYS` / `X-API-Key` บน `/v1/mgmt/*`. ที่เก็บคือ `OPS_STORE_BACKEND`. ไบต์ไฟล์อยู่ที่ `blobs/{sha256}` ผ่าน `REGISTRY_BACKEND` อยู่แล้ว การคัดลอกเมทาดาทาชี้ sha256 เดิมได้

### 3. รับสตรีม RTSP, WebRTC, และ CCTV จริง / Live RTSP, WebRTC, and CCTV ingest

**ทำอะไร / What to build.** เปิด URL ที่ลงทะเบียนไว้ แล้วดึงเฟรมหรือเสียงเข้าคิวงานของโปรเจกต์นั้น ตั้ง `ingest=true` เฉพาะเมื่อไบต์ไหลจริง งานชนิด `video` วันนี้ก็เป็นสถานะอย่างเดียว (`executor=stub`) — งานนี้คือการเปิดสตรีม ไม่ใช่ตัวแปลงไฟล์วิดีโอใหม่ และไม่ใช่ทะเบียนกล้อง

Open the registered URL and pull frames or audio into that project's job. Set `ingest=true` only when bytes actually flow. A `video` job is still status-only today. This item opens the stream. It is not a new file transcoder and not a camera registry.

**ที่ไหน / Where.** `apps/mgmt/app/services/stream.py` (ลงทะเบียนอย่างเดียว, ที่เก็บอยู่ในโปรเซส), `apps/mgmt/app/api/v1/stream.py`, `apps/mgmt/app/jobs/executor.py` (สาขา `stream` และข้อความ `video`), `apps/console/src/panels/StreamsPanel.tsx`

**ค่าที่รออยู่ / Config already waiting.** ไม่มี URL ของตัวรับสตรีม เส้นที่มีอยู่คือ `POST /v1/core/stream/sources` ด้วย `kind` เป็น `rtsp`, `webrtc`, หรือ `audio` และฟิลด์ `url`. สคีมที่รับแล้ว: RTSP `rtsp`/`rtsps`, WebRTC และ audio เป็น `http`/`https`. คิวคืองาน `JOB_QUEUE_BACKEND` เดิม

---

## ต้องใช้ GPU / Needs a GPU

ข้อ 4 และ 5 ใช้ไฟล์ที่มีบน main แล้ว ข้อ 6 และ 7 เป็นโค้ดที่ต้องมีโปรเซสจากข้อ 4 ก่อน  
Items 4 and 5 use files already on main. Items 6 and 7 are code that needs the processes from item 4.

### 4. เปิดโปรเซส vLLM, TGI, Triton และ CUDA ของ face, vision, train / Run vLLM, TGI, Triton, and CUDA for face, vision, and train

**ทำอะไร / What to build.** Repo นี้ไม่สตาร์ทสามโปรเซสนั้น และอิมเมจเริ่มต้นเป็น mock/stub บนเครื่อง NVIDIA ให้สตาร์ท overlay CUDA ที่มีอยู่ แล้วรัน Triton, vLLM, และ TGI นอก repo นี้ (คนละโปรเซส) จากนั้นใส่ URL ใน BFF ไม่ต้องเขียนเซิร์ฟเวอร์ใหม่ใน `apps/`

This repo does not start those three processes, and the default images are mock/stub. On the NVIDIA machine, start the CUDA overlays that already exist, run Triton, vLLM, and TGI as separate processes outside this repo, then set the URLs on the BFF. Do not add a new server under `apps/`.

**ที่ไหน / Where.** `deploy/docker-compose.face.gpu.yml`, `deploy/Dockerfile.face.gpu`, `deploy/docker-compose.vision.gpu.yml`, `deploy/Dockerfile.vision.gpu`, `deploy/docker-compose.registry.gpu.yml`, `deploy/Dockerfile.registry.gpu`. คู่มือย่อย: `docs/ops/face-gpu.md`, `docs/ops/vision-gpu.md`, `docs/ops/registry-s3.md`. ไม่มี service Triton/vLLM/TGI ใน `deploy/`

**ค่าที่รออยู่ / Config already waiting.**

| งาน | ตัวแปร |
|---|---|
| Face CUDA | `FACE_ENGINE=insightface`, `FACE_DEVICE=cuda:0` |
| Vision CUDA | `VISION_ENGINE=ultralytics`, `VISION_DEVICE=cuda:0` |
| Train CUDA | `TRAIN_BACKEND=ultralytics`, `TRAIN_DEVICE` |
| ชี้ BFF ไปเซิร์ฟเวอร์ | `TRITON_URL`, `VLLM_URL`, `TGI_URL`, `LLM_MODEL_ID` |

ถ้าตั้งทั้ง `VLLM_URL` และ `TGI_URL` ให้ตั้ง `LLM_SERVING_BACKEND=vllm` หรือ `tgi`. แชทยิงต่อเมื่อ URL นั้นตอบ `/health` หรือเส้น info. URL ว่างจะไม่ถูกเรียก

### 5. ทดลอง oneshot บนเครื่อง NVIDIA / NVIDIA oneshot smoke

**ทำอะไร / What to build.** ไม่มีสคริปต์ smoke ใน `scripts/` และ CI ห้ามใช้ CUDA งานคือรันสูตรใน [`docs/ops/oneshot-runtime.md`](oneshot-runtime.md) บนเครื่องที่มี `nvidia-smi` แล้วเช็คห้าคำสั่ง `curl` ในหัวข้อ Verify ของไฟล์นั้น Compose ชุดนั้นไม่สตาร์ท Triton, vLLM, หรือ TGI — smoke นี้พิสูจน์ gateway, face CUDA, vision CUDA, registry/MinIO, และ BFF

There is no smoke script under `scripts/`, and CI must not use CUDA. Run the recipe in [`docs/ops/oneshot-runtime.md`](oneshot-runtime.md) on a host where `nvidia-smi` works, then run the five `curl` checks in that file's Verify section. That compose file does not start Triton, vLLM, or TGI. This smoke proves gateway, face CUDA, vision CUDA, registry/MinIO, and the BFF.

**ที่ไหน / Where.** `docs/ops/oneshot-runtime.md` และไฟล์ compose ที่ไฟล์นั้นระบุ อย่าเพิ่ม CUDA ใน `scripts/test_all.sh`

**ค่าที่รออยู่ / Config already waiting.** `CORE_API_KEYS`, `GOOGLE_API_KEY` (เกตเวย์จะ 503 ที่ LLM/STT/TTS ถ้าไม่มี), `REGISTRY_S3_*` (ค่าเริ่มของ MinIO ในเอกสาร), และสี่ชื่อ GPU ในข้อ 4 ถ้าจะชี้เซิร์ฟเวอร์เพิ่ม

### 6. ให้ Triton infer ได้จริง และส่ง detect ผ่าน Triton / Triton live inference and routing detect through Triton

**ทำอะไร / What to build.** ไคลเอนต์จริงแทนสตับ เมื่อ `TRITON_URL` ตอบและ infer สำเร็จ ค่อยตั้ง `live` เป็น true และให้ vision/face detect ไปทางนั้น URL ว่างหรือเซิร์ฟเวอร์ไม่ตอบ ต้องยังใช้เอนจินในโปรเซส และ infer ยัง 503 อย่าเพิ่มหน้าแอดมิน Triton

A real client in place of the stubs. Set `live` true only when `TRITON_URL` answers and infer succeeds, and send vision and face detect through it. An empty URL, or a server that does not answer, must keep the in-process engines, and infer stays 503. Do not add a Triton admin page.

**ที่ไหน / Where.** `apps/mgmt/app/services/inference.py` (`refuse_triton` คืน 503 เสมอ, `live` เป็น false เสมอ), `apps/mgmt/app/api/v1/inference.py`, `apps/vision/app/services/vision/triton_stub.py` (`predict_yolo` คืน `None`), `apps/face/app/services/face/triton_stub.py` (`predict_face_embeddings` คืน `None`), จุดเรียกใน `apps/vision/app/services/vision/ultralytics_engine.py` และเอนจิน face

**ค่าที่รออยู่ / Config already waiting.** `TRITON_URL`. ถ้าว่าง `TRITON_VISION_URL` และ `TRITON_FACE_URL` ยังเลือกเป้าหมายของ health probe บน BFF. `VISION_TRITON_URL` อยู่ที่โปรเซส vision แต่สตับไม่ส่งคำขอ สัญญาใน `contracts/openapi.yaml` เขียนไว้แล้วว่า `live` เป็น false และ infer เป็น 503

### 7. Dynamic batching / การรวมเฟรมเป็นแบตช์

**ทำอะไร / What to build.** รวมเฟรมที่รอในคิวเป็นการฟอร์เวิร์ดครั้งเดียวบน GPU คิววันนี้เป็น FIFO หนึ่งงานต่อเวิร์กเกอร์ `POST /v1/vision/detect/batch` เป็นรายการรูปในคำขอ HTTP ไม่ใช่การรวมคำขอที่มาพร้อมกัน หลังข้อ 6 ให้แบตช์ของ Triton ใช้คอนฟิกโมเดลบนเซิร์ฟเวอร์นั้น

Group queued frames into one GPU forward. Today's queues are FIFO, one job per worker. `POST /v1/vision/detect/batch` is a list of images on one HTTP call, not a merge of concurrent calls. After item 6, Triton dynamic batching belongs in that server's model config.

**ที่ไหน / Where.** `apps/vision/app/services/vision/queue.py`, `apps/face/app/services/face/queue.py`, `detect_batch` ใน `apps/vision/app/services/vision/ultralytics_engine.py`. ไม่มีไฟล์คอนฟิกแบตช์ของ Triton ใน repo

**ค่าที่รออยู่ / Config already waiting.** `VISION_GPU_WORKERS`, `VISION_GPU_QUEUE_SIZE` (ค่าเริ่ม 64), `FACE_GPU_WORKERS`, `FACE_GPU_QUEUE_SIZE` (ค่าเริ่ม 64). ไม่มีตัวแปร `MAX_BATCH`
