# Deploying to Kubernetes

The manifests in `deploy/k8s/base/` run the same four parts as
`docker-compose.prod.yml`, for a cluster with the Traefik ingress controller.
The examples use MicroK8s; on another distribution drop the `microk8s`
prefix. This is a prototype deployment, not a high-availability setup.

```text
internet ──HTTPS──▶ Traefik ──/chat/──▶ app ──▶ db, embed
```

| Part | Kubernetes object |
|---|---|
| `db` | StatefulSet `recommender-db` with a 5 Gi volume (the only data to back up) |
| `embed` | Deployment `recommender-embed`; the model is cached on a 2 Gi volume |
| `migrate` | Init container of the app pod: `alembic upgrade head`, then the catalogue ingest |
| `app` | Deployment `recommender-app`, one replica (rate limits are per process) |
| reverse proxy | Traefik `IngressRoute` under `/chat/`, with middlewares that redirect `/chat` to `/chat/`, strip the prefix and add the security headers |

The init container fails until `db` and `embed` are ready, and Kubernetes
retries it with a growing delay, so the first start can take a few minutes
after the embedding model has downloaded.

## Before you start

- Traefik, with its `traefik.io` custom resources (Traefik 2.10 or later).
- A default storage class. On MicroK8s: `microk8s enable dns hostpath-storage`.
- A TLS certificate for the host, as a secret or through cert-manager or a
  Traefik certificate resolver.
- The values of `.env.production.example`: the database password, the
  Keycloak realm and the llama.cpp server URL.

## Build the image

The catalogue is generated, not in git, and is built into the image (see
[ingestion.md](ingestion.md#catalogue-sync-from-saved-pages)), so build the
image where you generated it:

```bash
python -m app.catalogue_fetch corpus && python -m app.catalogue_sync corpus
docker build -t ghcr.io/enertef/ai-driven-recommendation-engine:2026-12-23 .
```

On a single-node MicroK8s, load it into the cluster without a registry:

```bash
docker save ghcr.io/enertef/ai-driven-recommendation-engine:2026-12-23 | microk8s ctr image import -
```

On a cluster with several nodes, push it to a registry the nodes can pull
from instead.

## Configure

Create the secret from the same file as the VM deployment. Its optional
values override the defaults in `deploy/k8s/base/kustomization.yaml`:

```bash
microk8s kubectl create namespace enertef-services
microk8s kubectl -n enertef-services create secret generic recommender-env --from-env-file=.env.production
```

The namespace is created once, outside the manifests, so that deleting
this app never deletes a namespace other apps share. Then write an overlay
in `deploy/k8s/local/`, which is git-ignored, with the namespace, the image
tag, the host, the TLS setting and the namespace Traefik runs in:

```yaml
# deploy/k8s/local/kustomization.yaml
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
namespace: enertef-services
resources:
  - ../base
images:
  - name: ghcr.io/enertef/ai-driven-recommendation-engine
    newTag: 2026-12-23
patches:
  - target: { kind: IngressRoute, name: recommender }
    patch: |-
      - op: replace
        path: /spec/routes/0/match
        value: Host(`recommender.example.eu`) && (Path(`/chat`) || PathPrefix(`/chat/`))
      - op: replace
        path: /spec/tls
        value: { secretName: recommender-example-eu-tls }
  - target: { kind: NetworkPolicy, name: recommender-app }
    patch: |-
      - op: replace
        path: /spec/ingress/0/from/0/namespaceSelector/matchLabels/kubernetes.io~1metadata.name
        value: traefik
```

The NetworkPolicy lets only Traefik's namespace reach the app. The app
trusts `X-Forwarded-For` from its peers and rate-limits guests by that
address, so keep the policy, and check that your network plugin enforces it
(Calico, the MicroK8s default, does). With a wrong namespace the app is
unreachable through Traefik.

## Start and update

```bash
microk8s kubectl apply -k deploy/k8s/local
microk8s kubectl -n enertef-services get pods
microk8s kubectl -n enertef-services logs deploy/recommender-app -c migrate
```

To deploy a new version or catalogue, build and load the image under a new
tag, set it in the overlay and apply again. The app pod is replaced, not
rolled, so two pods never run migrations at the same time.

## Documents

Documents are not built into the image. Load them from the corpus folder of
the checkout (see [deployment.md](deployment.md#documents-and-agent-mode)),
through port forwards to the database and the embedding service:

```bash
microk8s kubectl -n enertef-services port-forward svc/recommender-db 5432 &
microk8s kubectl -n enertef-services port-forward svc/recommender-embed 8080 &
export DATABASE_URL=postgresql://enertef:<password>@localhost:5432/enertef
export EMBEDDING_BASE_URL=http://localhost:8080/v1
python -m app.load corpus            # writes new and changed documents unpublished, prints the diff
python -m app.load corpus --approve  # after reviewing it: the app may use them
```

## Operations

- **Logs:** `microk8s kubectl -n enertef-services logs -f deploy/recommender-app`.
- **Backup:** `microk8s kubectl -n enertef-services exec recommender-db-0 -- pg_dump -U enertef enertef > enertef-$(date +%F).sql`.
  Restore into the same image (`pgvector/pgvector:pg16-trixie`).
- **Timeouts:** an agent turn can take 20 s or more. Traefik does not time
  out waiting for a response by default; if your installation sets
  `responseHeaderTimeout`, keep it above 150 s.
