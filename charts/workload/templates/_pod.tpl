{{- define "workload.labels" -}}
app.kubernetes.io/name: {{ .Values.name | quote }}
{{- end -}}

{{/* The metadata every object carries. Argo CD supplies the namespace. */}}
{{- define "workload.metadata" -}}
name: {{ .Values.name | quote }}
namespace: {{ .Release.Namespace }}
{{- end -}}

{{/* The pod is the same for every type. The clusters refuse a pod that loosens it. */}}
{{- define "workload.pod" -}}
metadata:
  labels:
    {{- include "workload.labels" . | nindent 4 }}
spec:
  serviceAccountName: {{ .Values.name | quote }}
  automountServiceAccountToken: false
  {{- if has .Values.type (list "job" "cronjob") }}
  restartPolicy: Never
  {{- end }}
  {{- if .Values.disk }}
  # Time to finish writing to the disk.
  terminationGracePeriodSeconds: 120
  {{- else if eq .Values.type "http" }}
  # The 60 second pause below, plus 30 seconds for the service to shut down.
  terminationGracePeriodSeconds: 90
  {{- end }}
  securityContext:
    runAsNonRoot: true
    {{- if .Values.disk }}
    # A new disk belongs to root. This group may write to it, whatever user the image runs as.
    fsGroup: 10001
    fsGroupChangePolicy: OnRootMismatch
    {{- end }}
    seccompProfile:
      type: RuntimeDefault
  containers:
    - name: {{ ternary "api" "main" (eq .Values.type "http") }}
      {{- with .Values.image }}
      # With a digest, the cluster pulls exactly that image, and a tag before it is a label for people.
      image: {{ .repository }}{{ with .tag }}:{{ . }}{{ end }}{{ with .digest }}@{{ . }}{{ end }}
      {{- end }}
      {{- with .Values.command }}
      command: {{ toJson . }}
      {{- end }}
      {{- with .Values.env }}
      env:
        {{- range $name, $value := . }}
        - name: {{ $name | quote }}
          value: {{ $value | quote }}
        {{- end }}
      {{- end }}
      {{- if eq .Values.type "http" }}
      ports:
        - name: http
          containerPort: 8080
      readinessProbe:
        httpGet:
          path: {{ .Values.healthPath | default "/healthz" }}
          port: http
      {{- if not .Values.disk }}
      # Keep answering while the load balancer stops sending requests here.
      # Without this, visitors get errors for a few seconds in every release.
      # https://cloud.google.com/kubernetes-engine/docs/troubleshooting/load-balancing
      lifecycle:
        preStop:
          sleep:
            seconds: 60
      {{- end }}
      {{- end }}
      securityContext:
        allowPrivilegeEscalation: false
        readOnlyRootFilesystem: true
        capabilities:
          drop: ["ALL"]
      resources:
        {{- toYaml .Values.resources | nindent 8 }}
      {{- if .Values.disk }}
      volumeMounts:
        - name: disk
          mountPath: /data
  volumes:
    - name: disk
      persistentVolumeClaim:
        claimName: {{ .Values.name | quote }}
      {{- end }}
{{- end -}}

{{- define "workload.job" -}}
backoffLimit: {{ .Values.backoffLimit }}
activeDeadlineSeconds: {{ .Values.activeDeadlineSeconds }}
template:
  {{- include "workload.pod" . | nindent 2 }}
{{- end -}}
