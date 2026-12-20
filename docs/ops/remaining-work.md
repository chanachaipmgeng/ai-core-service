# งานที่เหลือ / Remaining work

ตรวจกับโค้ดบน `main` (OpenAPI 0.17.0, 2026-12-20) รายการด้านล่างคือสิ่งที่โค้ดยังไม่มี หรือยังไม่ได้ทดสอบบนเครื่องจริง  
Checked against the code on `main` (OpenAPI 0.17.0, 2026-12-20). The items below are what the code still lacks, or what has not run on real hardware yet.

ภาพของระบบที่รันอยู่: [`docs/system.md`](../system.md)  
What is running now: [`docs/system.md`](../system.md).

ลำดับ: ข้อ 1 ต้องตัดสินใจขอบเขตก่อน ข้อ 2–3 ต้องมี Kubernetes cluster ข้อ 4–7 ต้องมีเครื่อง NVIDIA (ข้อ 7 ฝั่ง vision เสร็จแล้ว)  
Order: item 1 needs a scope decision first. Items 2–3 need a Kubernetes cluster. Items 4–7 need an NVIDIA machine (the vision part of item 7 is done).

## สิ่งที่มีบน main แล้ว / Already on main

อย่าสร้างซ้ำ / Do not rebuild these:

**บริการ / Services**

- Image OCR (PNG/JPEG, RapidOCR) และ scanned PDF (`pypdfium2` แล้ว RapidOCR)
- Nano Banana 3 generate-and-store: gateway `POST /v1/images/generate`, BFF `POST /v1/core/images/generate`, media `kind=generated` (ADR-025). Live Gemini image calls have not been run on this machine yet
- RAG ที่อยู่รอดหลังรีสตาร์ท (`fs` หรือ `postgres`) และ pgvector แบบเลือกเปิด (`RAG_VECTOR_BACKEND=pgvector`, ADR-022)
- ทางไปกลับตัวแก้ป้ายภายนอก: `GET /v1/datasets/{id}/export`, `POST /v1/datasets/{id}/import` (ADR-019)
- งานข้ามโปรเจกต์: `POST /v1/mgmt/copy` คัดลอก media และเอกสาร RAG (ADR-020)
- Dynamic batching ของ vision detect (`VISION_MAX_BATCH`, `VISION_BATCH_WINDOW_MS`, ข้อ 7)
- งาน train ที่ล้ม: retry, กู้คืนหลังรีสตาร์ท, ต่อจาก `last.pt` (ADR-023) และเทียบผู้สมัครกับ production แบบออฟไลน์พร้อม promote gate (ADR-024)
- ชื่อตัดไป GPU ที่รอค่าอยู่แล้ว: `TRITON_URL`, `VLLM_URL`, `TGI_URL`, `LLM_MODEL_ID`

**ความปลอดภัย / Security** — [`security-baseline.md`](security-baseline.md)

- `APP_ENV=production` ไม่ยอมสตาร์ทถ้าใช้กุญแจ dev, กุญแจสั้น, CORS `*`, `PROXY_API_KEY` ว่างหรือซ้ำกับกุญแจลูกค้า, รหัส Postgres ค่าเริ่ม
- ค่า token คิดฝั่ง server (`TOKEN_COST_RULES`), จำกัดขนาด body (`CORE_MAX_BODY_BYTES`), webhook ห้ามยิงเข้าเครือข่ายภายใน และเซ็นด้วย HMAC
- ทุกอิมเมจรันเป็น non-root, console ไม่ฝังกุญแจ (ADR-017)

**ขยายระบบ / Scale-out**

- Migration แบบมีเวอร์ชัน (ADR-018), stream และ guardrail eval อยู่ใน ops store (ADR-021) จึงรัน BFF หลาย replica ได้
- Postgres connection pool ต่อโปรเซส (`OPS_DB_POOL_*`), หลาย worker ต่อ pod (`WEB_CONCURRENCY`)
- Redis rate control แบบ atomic (Lua) และ in-flight เป็น lease ที่หมดอายุเอง
- งาน: retry แบบ backoff, dead letter, `Idempotency-Key`, ดึง job กลับเมื่อ Redis worker ตาย (lease)
- Helm chart พร้อม HPA, PDB, NetworkPolicy ([`kubernetes.md`](kubernetes.md))
- เครือข่ายร่วม `ai-core-net` สำหรับหลายโปรเจกต์ พร้อม `scripts/onboard-project.ps1`, `scripts/e2e-integration.ps1` ([`multi-project-integration.md`](multi-project-integration.md))

**ติดตามระบบและคุณภาพ / Observability and quality**

- `X-Request-Id`, JSON log, `/metrics` (HTTP, คิว, ผลงาน, GPU), OpenTelemetry traces เมื่อตั้ง `OTEL_EXPORTER_OTLP_ENDPOINT` ([`observability.md`](observability.md))
- CI: lint, เทสต์ทุก suite บน Postgres + Redis, contract test ทุก process (schemathesis), pip-audit/npm audit, build อิมเมจ CPU, Helm
- Load test และ SLO: `scripts/load/bff.js`, [`slo.md`](slo.md) (~250 req/s ต่อโปรเซส BFF)
- โค้ดที่ใช้ร่วมกันอยู่ที่ `libs/ai_core_common` ไฟล์เดียว
- หน้า Jobs, Python client และ TypeScript client รองรับ retry, dead letter, `Idempotency-Key`

## ไม่อยู่ในแผนนี้ / Not in this plan

ของโปรดักต์ ไม่ย้ายเข้า repo นี้ / Stay in the product repos:

- แกลเลอรีเป็นแหล่งความจริง (enroll, 1:N, attendance) / galleries as the source of truth
- GraphRAG / Neo4j
- ROI และ PPE
- tenant RBAC / SSO

---

## ต้องตัดสินใจก่อน / Needs a decision first

### 1. รับสตรีม RTSP, WebRTC, และ CCTV จริง / Live RTSP, WebRTC, and CCTV ingest

**สถานะ / Status.** ยังไม่เริ่ม และ**ขัดกับกฎใน `AGENTS.md`** ที่ว่า "Stream does not ingest CCTV" ต้องแก้กฎนั้นก่อนถ้าจะทำ  
Not started, and it **conflicts with the `AGENTS.md` rule** "Stream does not ingest CCTV". That rule has to change first.

**ต้องตัดสินใจ / Decide**

- รันที่ไหน: ใน BFF, Redis worker, หรือโปรเซสใหม่ (`apps/stream`) — การเปิดสตรีมค้างไว้นานไม่ควรอยู่ใน BFF ที่รับ HTTP / where it runs: BFF, the Redis worker, or a new process; long-lived stream readers should not sit in the HTTP door
- ดึงเฟรมถี่แค่ไหนและส่งต่อไปที่ใด (vision detect, face detect, STT) / frame or audio sampling rate and where frames go
- ใช้ ffmpeg / PyAV หรือไม่ (เพิ่มขนาดอิมเมจ) / ffmpeg or PyAV (image size)
- ความเป็นส่วนตัว: เก็บเฟรมหรือไม่ เก็บนานเท่าไร / privacy: whether frames are stored, and for how long

**ทำอะไร / What to build.** เปิด URL ที่ลงทะเบียนไว้ แล้วดึงเฟรมหรือเสียงเข้าคิวงานของโปรเจกต์นั้น ตั้ง `ingest=true` เฉพาะเมื่อไบต์ไหลจริง ไม่ใช่ตัวแปลงไฟล์วิดีโอ และไม่ใช่ทะเบียนกล้องหรือโซน ROI  
Open the registered URL and pull frames or audio into that project's jobs. Set `ingest=true` only when bytes actually flow. Not a file transcoder, not a camera registry, not ROI zones.

**ที่ไหน / Where.** `apps/mgmt/app/services/stream.py` (ลงทะเบียนอย่างเดียว เก็บใน ops store ตาม ADR-021), `apps/mgmt/app/api/v1/stream.py`, `apps/mgmt/app/jobs/executor.py` (สาขา `stream` และงาน `video` ที่ยังเป็นสถานะอย่างเดียว), `apps/console/src/panels/StreamsPanel.tsx`

---

## ต้องใช้ Kubernetes cluster / Needs a Kubernetes cluster

sandbox ที่ใช้พัฒนารัน pod ไม่ได้ จึงตรวจ chart ได้แค่ dry run บน API server และรันอิมเมจด้วย env เดียวกันใน Docker  
The development sandbox could not run pods, so the chart was only checked with a server-side dry run and by running the images with the same env in Docker.

### 2. ตรวจ NetworkPolicy บน cluster จริง / Check NetworkPolicy on a real cluster

ติดตั้ง `deploy/helm/ai-core` บน cluster ที่ CNI บังคับ NetworkPolicy (Calico, Cilium) แล้วรันคำสั่งตรวจในหัวข้อ Verified ของ [`kubernetes.md`](kubernetes.md): pod อื่นต้องเรียก gateway/face/vision/registry ไม่ได้ BFF และ worker ต้องเรียกได้ Prometheus ต้อง scrape `/metrics` ได้เมื่อตั้ง `networkPolicy.metricsFrom`  
Install the chart on a cluster whose CNI enforces NetworkPolicy, then run the check in the Verified section of `kubernetes.md`: other pods must not reach the upstreams, the BFF and worker must, and Prometheus must scrape `/metrics` when `networkPolicy.metricsFrom` is set.

### 3. Load test บน staging ที่เปิด HPA / Load test on staging with the HPA on

รัน `scripts/load/bff.js` (ดู [`slo.md`](slo.md)) กับ staging ที่ใช้ Postgres และ Redis จริง บันทึกจำนวน replica เทียบ throughput และยืนยันว่า HPA ขยายก่อนที่ p95 จะเกินเป้า  
Run `scripts/load/bff.js` against staging with real Postgres and Redis. Record replicas against throughput, and confirm the HPA scales out before p95 crosses the targets.

ต้องเตรียม / Prepare: `max_connections` ของ Postgres ต้องพอสำหรับ `pods × workers × OPS_DB_POOL_MAX` + worker pods หรือวาง PgBouncer ไว้ข้างหน้า  
Postgres `max_connections` must cover `pods × workers × OPS_DB_POOL_MAX` plus the worker pods, or put PgBouncer in front.

---

## ต้องใช้ GPU / Needs a GPU

ข้อ 4 และ 5 ใช้ไฟล์ที่มีบน main แล้ว ข้อ 6 และ 7 เป็นโค้ดที่ต้องมีโปรเซสจากข้อ 4 ก่อน  
Items 4 and 5 use files already on main. Items 6 and 7 are code that needs the processes from item 4.

### 4. เปิดโปรเซส vLLM, TGI, Triton และ CUDA ของ face, vision, train / Run vLLM, TGI, Triton, and CUDA for face, vision, and train

**ทำอะไร / What to build.** Repo นี้ไม่สตาร์ทสามโปรเซสนั้น และอิมเมจเริ่มต้นเป็น mock/stub บนเครื่อง NVIDIA ให้สตาร์ท overlay CUDA ที่มีอยู่ แล้วรัน Triton, vLLM, และ TGI นอก repo นี้ (คนละโปรเซส) จากนั้นใส่ URL ใน BFF ไม่ต้องเขียนเซิร์ฟเวอร์ใหม่ใน `apps/`

This repo does not start those three processes, and the default images are mock/stub. On the NVIDIA machine, start the CUDA overlays that already exist, run Triton, vLLM, and TGI as separate processes outside this repo, then set the URLs on the BFF. Do not add a new server under `apps/`.

**ที่ไหน / Where.** `deploy/docker-compose.face.gpu.yml`, `deploy/Dockerfile.face.gpu`, `deploy/docker-compose.vision.gpu.yml`, `deploy/Dockerfile.vision.gpu`, `deploy/docker-compose.registry.gpu.yml`, `deploy/Dockerfile.registry.gpu`. คู่มือย่อย: `docs/ops/face-gpu.md`, `docs/ops/vision-gpu.md`, `docs/ops/registry-s3.md`. ไม่มี service Triton/vLLM/TGI ใน `deploy/`. ใน Helm ใช้ `face.gpu`, `vision.gpu`, `registry.gpu` ([`kubernetes.md`](kubernetes.md))

**ค่าที่รออยู่ / Config already waiting.**

| งาน | ตัวแปร |
|---|---|
| Face CUDA | `FACE_ENGINE=insightface`, `FACE_DEVICE=cuda:0` |
| Vision CUDA | `VISION_ENGINE=ultralytics`, `VISION_DEVICE=cuda:0` |
| Train CUDA | `TRAIN_BACKEND=ultralytics`, `TRAIN_DEVICE` |
| ชี้ BFF ไปเซิร์ฟเวอร์ | `TRITON_URL`, `VLLM_URL`, `TGI_URL`, `LLM_MODEL_ID` |

ถ้าตั้งทั้ง `VLLM_URL` และ `TGI_URL` ให้ตั้ง `LLM_SERVING_BACKEND=vllm` หรือ `tgi`. แชทยิงต่อเมื่อ URL นั้นตอบ `/health` หรือเส้น info. URL ว่างจะไม่ถูกเรียก  
GPU worker ส่ง `POST /v1/mgmt/gpu/report` แล้ว `/metrics` จะมี `ai_core_gpu_*` ให้ดู / A GPU worker that posts `/v1/mgmt/gpu/report` shows up as `ai_core_gpu_*` on `/metrics`.

### 5. ทดลอง oneshot บนเครื่อง NVIDIA / NVIDIA oneshot smoke

**ทำอะไร / What to build.** รันสูตรใน [`docs/ops/oneshot-runtime.md`](oneshot-runtime.md) บนเครื่องที่มี `nvidia-smi` แล้วเช็คคำสั่ง `curl` ในหัวข้อ Verify ของไฟล์นั้น CI ห้ามใช้ CUDA และไม่มีสคริปต์ smoke ใน `scripts/` (`scripts/dev-stack.ps1 -Gpu` แค่เพิ่ม overlay CUDA ไม่ได้ตรวจอะไร)

Run the recipe in [`docs/ops/oneshot-runtime.md`](oneshot-runtime.md) on a host where `nvidia-smi` works, then run the `curl` checks in its Verify section. CI must not use CUDA, and there is no smoke script under `scripts/` (`scripts/dev-stack.ps1 -Gpu` adds the CUDA overlays but checks nothing).

**ตรวจเพิ่ม / Also check.** อิมเมจ GPU ทั้งสาม (`Dockerfile.*.gpu`) ยังไม่เคย build หลังย้ายโค้ดที่ใช้ร่วมกันไป `libs/ai_core_common` (เพิ่ม `COPY libs` และ `PYTHONPATH` แล้วแต่ยังไม่ได้ build) ให้ build และเช็คว่า `/ready`, `X-Request-Id` และ `/metrics` ทำงาน  
The three GPU images have not been built since shared code moved to `libs/ai_core_common` (the `COPY libs` and `PYTHONPATH` lines are in, but untested). Build them and check `/ready`, `X-Request-Id`, and `/metrics`.

**ค่าที่รออยู่ / Config already waiting.** `CORE_API_KEYS`, `GOOGLE_API_KEY` (เกตเวย์จะ 503 ที่ LLM/STT/TTS/images ถ้าไม่มี), `REGISTRY_S3_*` (ค่าเริ่มของ MinIO ในเอกสาร), และสี่ชื่อ GPU ในข้อ 4

### 6. ให้ Triton infer ได้จริง และส่ง detect ผ่าน Triton / Triton live inference and routing detect through Triton

**ทำอะไร / What to build.** ไคลเอนต์จริงแทนสตับ เมื่อ `TRITON_URL` ตอบและ infer สำเร็จ ค่อยตั้ง `live` เป็น true และให้ vision/face detect ไปทางนั้น URL ว่างหรือเซิร์ฟเวอร์ไม่ตอบ ต้องยังใช้เอนจินในโปรเซส และ infer ยัง 503 อย่าเพิ่มหน้าแอดมิน Triton ต้องแก้กฎ Triton stub-only ใน `AGENTS.md` (ADR-008, ADR-014) พร้อมกัน

A real client in place of the stubs. Set `live` true only when `TRITON_URL` answers and infer succeeds, and send vision and face detect through it. An empty URL, or a server that does not answer, must keep the in-process engines, and infer stays 503. Do not add a Triton admin page. The Triton stub-only rule in `AGENTS.md` (ADR-008, ADR-014) changes with it.

**ที่ไหน / Where.** `apps/mgmt/app/services/inference.py` (`refuse_triton` คืน 503 เสมอ, `live` เป็น false เสมอ), `apps/mgmt/app/api/v1/inference.py`, `apps/vision/app/services/vision/triton_stub.py` (`predict_yolo` คืน `None`), `apps/face/app/services/face/triton_stub.py` (`predict_face_embeddings` คืน `None`), จุดเรียกใน `apps/vision/app/services/vision/ultralytics_engine.py` และเอนจิน face. Contract test (`tests/test_contract.py`) จะจับถ้า response ไม่ตรง `contracts/openapi.yaml`

### 7. Dynamic batching / การรวมเฟรมเป็นแบตช์

**เสร็จแล้วฝั่ง vision / Done for vision** (2026-12-04). `POST /v1/vision/detect` แบบเฟรมเดียวที่มาพร้อมกัน และใช้โมเดลกับพารามิเตอร์เดียวกัน จะถูกรวมเป็นการฟอร์เวิร์ดครั้งเดียว ค่าเริ่ม `VISION_MAX_BATCH=1` (ปิด) overlay GPU ตั้งไว้ 8

Concurrent single-frame `POST /v1/vision/detect` calls that share model and predict parameters, queued within `VISION_BATCH_WINDOW_MS`, share one forward of at most `VISION_MAX_BATCH` frames. Default `1` (off). `deploy/docker-compose.vision.gpu.yml` sets 8. Code: `run_vision_detect_batched` in `apps/vision/app/services/vision/queue.py`. Tests: `apps/vision/tests/test_vision_batching.py`.

**ที่เหลือ / Still open.**

- Face: `apps/face/app/services/face/queue.py` ยังเป็น FIFO หนึ่งงานต่อเวิร์กเกอร์ ไม่มี `FACE_MAX_BATCH` / the face queue is still FIFO, one job per worker, with no batch setting.
- Triton: หลังข้อ 6 ให้แบตช์ของ Triton ใช้คอนฟิกโมเดลบนเซิร์ฟเวอร์นั้น ไม่มีไฟล์ `config.pbtxt` ใน repo / after item 6, Triton dynamic batching belongs in that server's model config. There is no `config.pbtxt` in this repo.
- ไม่มีผลวัดบน GPU ใน repo ว่าค่า 8 กับหน้าต่าง 5 ms เหมาะไหม (`scripts/load/bff.js` ไม่ยิง vision) / no GPU measurement in the repo for 8 frames and a 5 ms window. Worth doing with item 5.

**ค่าที่รออยู่ / Config already waiting.** `VISION_MAX_BATCH`, `VISION_BATCH_WINDOW_MS` (ค่าเริ่ม 5), `VISION_GPU_WORKERS`, `VISION_GPU_QUEUE_SIZE` (ค่าเริ่ม 64), `FACE_GPU_WORKERS`, `FACE_GPU_QUEUE_SIZE` (ค่าเริ่ม 64)

---

## ทำทีหลังได้ / Later, optional

งานเล็กที่ทำบน CPU ได้ ไม่บล็อกอะไร / Small CPU items that block nothing:

- Metrics โควตาต่อโปรเจกต์ (token ที่ใช้, เหลือ, จำนวนครั้งที่โดน 429) / per-project quota metrics
- บันทึก usage/audit แบบ batch เพื่อลดการเขียน DB ต่อคำขอ ([`slo.md`](slo.md)) / batch usage and audit writes
- คิว Postgres แบบ in-process ยังรับงานได้แค่ replica เดียว หลาย replica ให้ใช้ `JOB_QUEUE_BACKEND=redis` (ค่าเริ่มใน Helm) / the in-process Postgres queue is single-replica; several replicas use Redis
- การส่งงานซ้ำเป็นแบบ at-least-once: job อาจรันซ้ำถ้า worker ขาดการติดต่อ Redis นานเกิน lease / delivery is at least once
- ไม่ได้เปลี่ยนชื่อ package `app` ของแต่ละโปรเซส (ต้องแก้ import ทั้งหมด ได้ประโยชน์น้อยเมื่อไม่มีไฟล์ก๊อปแล้ว) / the `app` packages were not renamed
