{{- define "workload.labels" -}}
app.kubernetes.io/name: {{ .Values.name | quote }}
{{- end -}}

{{/* The metadata every object carries. Argo CD supplies the namespace. */}}
{{- define "workload.metadata" -}}
name: {{ .Values.name | quote }}
namespace: {{ .Release.Namespace }}
{{- end -}}

{{/*
The metadata of the Deployment, Job or CronJob. With a secret, Argo CD first applies the locked
secret and waits until the cluster has opened it. Otherwise a new pod could start with the old value.
*/}}
{{- define "workload.metadataAfterSecret" -}}
{{ include "workload.metadata" . }}
{{- if .Values.secret }}
annotations:
  argocd.argoproj.io/sync-wave: "1"
{{- end }}
{{- end -}}

{{/*
The workload's locked secret, as it is in the service's repository: templates/<name>-app.yaml, next
to values.yaml. Helm calls it by the name of the service's own chart, which is this chart's parent.
*/}}
{{- define "workload.lockedSecret" -}}
{{- $folder := trimSuffix (printf "/charts/%s/templates" .Chart.Name) .Template.BasePath }}
{{- $text := include (printf "%s/templates/%s-app.yaml" $folder .Values.name) . }}
{{- $locked := fromYaml $text }}
{{- if or (ne (toString $locked.kind) "SealedSecret") (ne (toString (dig "metadata" "name" "" $locked)) (printf "%s-app" .Values.name)) }}
{{- fail (printf "templates/%s-app.yaml must hold one SealedSecret named %s-app. If it holds a plain Secret, replace the password, because Git keeps it." .Values.name .Values.name) }}
{{- end }}
{{- $text }}
{{- end -}}

{{/* The pod is the same for every type. The clusters refuse a pod that loosens it. */}}
{{- define "workload.pod" -}}
metadata:
  labels:
    {{- include "workload.labels" . | nindent 4 }}
  {{- if .Values.secret }}
  {{- $locked := include "workload.lockedSecret" . }}
  {{- if has .Values.type (list "http" "worker") }}
  annotations:
    # A changed secret changes this line, which starts new pods. Kubernetes alone would not.
    platform.thecloudgeek.io/secret: {{ sha256sum $locked }}
  {{- end }}
  {{- end }}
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
      {{- if .Values.secret }}
      # Each key of the secret is a file here.
      volumeMounts:
        - name: {{ printf "%s-app" .Values.name }}
          mountPath: /var/run/pf-app
          readOnly: true
  volumes:
    - name: {{ printf "%s-app" .Values.name }}
      secret:
        secretName: {{ printf "%s-app" .Values.name }}
        defaultMode: 0444
      {{- end }}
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
