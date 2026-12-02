{{- define "ai-core.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "ai-core.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{/* selector labels for one component: (dict "root" $ "component" "mgmt") */}}
{{- define "ai-core.selector" -}}
app.kubernetes.io/name: {{ .root.Chart.Name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{- define "ai-core.image" -}}
{{- $reg := .root.Values.image.registry -}}
{{- $tag := default .root.Chart.AppVersion .root.Values.image.tag -}}
{{- if $reg -}}{{ printf "%s/%s:%s" $reg .name $tag }}{{- else -}}{{ printf "%s:%s" .name $tag }}{{- end -}}
{{- end -}}

{{- define "ai-core.secretName" -}}
{{- default (printf "%s-secrets" (include "ai-core.fullname" .)) .Values.secrets.existingSecret -}}
{{- end -}}

{{- define "ai-core.svc" -}}
{{- printf "%s-%s" (include "ai-core.fullname" .root) .component -}}
{{- end -}}

{{/* Settings every process reads. */}}
{{- define "ai-core.commonEnv" -}}
- name: APP_ENV
  value: {{ .Values.appEnv | quote }}
- name: CORS_ALLOW_ORIGINS
  value: {{ .Values.corsAllowOrigins | quote }}
- name: LOG_FORMAT
  value: {{ .Values.logFormat | quote }}
- name: LOG_LEVEL
  value: {{ .Values.logLevel | quote }}
- name: PYTHONDONTWRITEBYTECODE
  value: "1"
{{- with .Values.tracing.otlpEndpoint }}
- name: OTEL_EXPORTER_OTLP_ENDPOINT
  value: {{ . | quote }}
{{- end }}
{{- end -}}

{{- define "ai-core.optionalSecretEnv" -}}
{{- $secret := include "ai-core.secretName" .root -}}
{{- range .keys }}
- name: {{ . }}
  valueFrom:
    secretKeyRef: { name: {{ $secret }}, key: {{ . }}, optional: true }
{{- end }}
{{- end -}}

{{/* Env shared by the BFF and the Redis worker. */}}
{{- define "ai-core.mgmtEnv" -}}
{{- $secret := include "ai-core.secretName" . -}}
{{ include "ai-core.commonEnv" . }}
- name: CORE_API_KEYS
  valueFrom: { secretKeyRef: { name: {{ $secret }}, key: CORE_API_KEYS } }
- name: PROXY_API_KEY
  valueFrom: { secretKeyRef: { name: {{ $secret }}, key: UPSTREAM_API_KEY } }
- name: OPS_STORE_BACKEND
  value: {{ .Values.mgmt.opsStoreBackend | quote }}
{{- if eq .Values.mgmt.opsStoreBackend "postgres" }}
- name: OPS_DATABASE_URL
  valueFrom: { secretKeyRef: { name: {{ $secret }}, key: OPS_DATABASE_URL } }
{{- end }}
- name: OPS_STORE_DIR
  value: /tmp/ops
- name: OPS_AUTO_MIGRATE
  value: {{ eq .Values.mgmt.migrations "startup" | quote }}
- name: RAG_VECTOR_BACKEND
  value: {{ .Values.mgmt.ragVectorBackend | quote }}
- name: JOB_QUEUE_BACKEND
  value: {{ .Values.mgmt.jobQueueBackend | quote }}
- name: CONTROLS_BACKEND
  value: {{ .Values.mgmt.controlsBackend | quote }}
{{- if or (eq .Values.mgmt.jobQueueBackend "redis") (eq .Values.mgmt.controlsBackend "redis") }}
- name: REDIS_URL
  valueFrom: { secretKeyRef: { name: {{ $secret }}, key: REDIS_URL } }
{{- end }}
- name: GATEWAY_URL
  value: {{ printf "http://%s:%v" (include "ai-core.svc" (dict "root" . "component" "gateway")) .Values.gateway.port | quote }}
- name: FACE_URL
  value: {{ printf "http://%s:%v" (include "ai-core.svc" (dict "root" . "component" "face")) .Values.face.port | quote }}
- name: VISION_URL
  value: {{ printf "http://%s:%v" (include "ai-core.svc" (dict "root" . "component" "vision")) .Values.vision.port | quote }}
- name: REGISTRY_URL
  value: {{ printf "http://%s:%v" (include "ai-core.svc" (dict "root" . "component" "registry")) .Values.registry.port | quote }}
- name: WEB_CONCURRENCY
  value: {{ .Values.mgmt.workers | default 1 | int | quote }}
- name: CORE_MAX_BODY_BYTES
  value: {{ .Values.mgmt.coreMaxBodyBytes | int64 | quote }}
{{- with .Values.mgmt.tokenCostRules }}
- name: TOKEN_COST_RULES
  value: {{ . | quote }}
{{- end }}
{{- with .Values.mgmt.webhookAllowedHosts }}
- name: JOB_WEBHOOK_ALLOWED_HOSTS
  value: {{ . | quote }}
{{- end }}
{{- include "ai-core.optionalSecretEnv" (dict "root" . "keys" (list "JOB_WEBHOOK_SECRET" "REGISTRY_S3_ACCESS_KEY" "REGISTRY_S3_SECRET_KEY")) }}
{{- range $k, $v := .Values.mgmt.env }}
- name: {{ $k }}
  value: {{ $v | quote }}
{{- end }}
{{- end -}}

{{- define "ai-core.probes" -}}
startupProbe:
  httpGet: { path: /health, port: http }
  periodSeconds: 5
  failureThreshold: 60
livenessProbe:
  httpGet: { path: /health, port: http }
  periodSeconds: 15
  timeoutSeconds: 5
  failureThreshold: 4
readinessProbe:
  httpGet: { path: /ready, port: http }
  periodSeconds: 10
  timeoutSeconds: 5
  failureThreshold: 3
{{- end -}}
