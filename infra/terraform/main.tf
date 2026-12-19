locals {
  api_image = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}/api:${var.api_image_tag}"
  secrets   = toset(["database-url", "jwt-secret", "anthropic-api-key"])
}

resource "google_project_service" "apis" {
  for_each           = toset(["run.googleapis.com", "artifactregistry.googleapis.com", "secretmanager.googleapis.com"])
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "images" {
  repository_id = var.name
  format        = "DOCKER"
  location      = var.region
  description   = "AML investigations container images"
  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions { keep_count = 10 }
  }
  depends_on = [google_project_service.apis]
}

# --- identity: the API runs as its own service account and can read only its own secrets ----------
resource "google_service_account" "api" {
  account_id   = "${var.name}-api"
  display_name = "AML investigations Ontology API"
}

resource "google_secret_manager_secret" "this" {
  for_each  = local.secrets
  secret_id = "${var.name}-${each.value}"
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_iam_member" "api_reads" {
  for_each  = local.secrets
  secret_id = google_secret_manager_secret.this[each.value].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.api.email}"
}

resource "random_password" "jwt" {
  length  = 48
  special = false
}

resource "google_secret_manager_secret_version" "jwt" {
  secret      = google_secret_manager_secret.this["jwt-secret"].id
  secret_data = random_password.jwt.result
}

resource "google_secret_manager_secret_version" "database_url" {
  secret      = google_secret_manager_secret.this["database-url"].id
  secret_data = var.database_url
}

# The Anthropic key is added out of band (never through Terraform variables), and only for live mode:
#   printf %s "$KEY" | gcloud secrets versions add aml-investigations-anthropic-api-key --data-file=-

# --- API service ---------------------------------------------------------------------------------
resource "google_cloud_run_v2_service" "api" {
  name                = "${var.name}-api"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account = google_service_account.api.email
    scaling {
      min_instance_count = 0
      max_instance_count = var.max_instances
    }
    containers {
      image   = local.api_image
      command = ["/app/backend/docker/api-entrypoint.sh"]
      ports { container_port = 8000 }
      resources {
        limits            = { cpu = "1", memory = "1Gi" }
        cpu_idle          = true
        startup_cpu_boost = true
      }
      env {
        name  = "ENVIRONMENT"
        value = "production"
      }
      env {
        name  = "LLM_MODE"
        value = var.llm_mode
      }
      env {
        name  = "CORS_ORIGINS"
        value = jsonencode([var.web_origin])
      }
      env {
        name  = "DATASET_ROOT"
        value = "/tmp/foundry"
      }
      env {
        name = "DATABASE_URL"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.this["database-url"].secret_id
            version = "latest"
          }
        }
      }
      env {
        name = "JWT_SECRET"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.this["jwt-secret"].secret_id
            version = "latest"
          }
        }
      }
      dynamic "env" {
        for_each = var.llm_mode == "live" ? [1] : []
        content {
          name = "ANTHROPIC_API_KEY"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.this["anthropic-api-key"].secret_id
              version = "latest"
            }
          }
        }
      }
      startup_probe {
        http_get { path = "/health" }
        period_seconds    = 3
        failure_threshold = 20
      }
      liveness_probe {
        tcp_socket { port = 8000 }
      }
    }
  }
  depends_on = [google_secret_manager_secret_iam_member.api_reads, google_secret_manager_secret_version.jwt, google_secret_manager_secret_version.database_url]
}

# Public demo: anyone can call the API (it still requires a persona token for every Ontology route).
resource "google_cloud_run_v2_service_iam_member" "public" {
  name     = google_cloud_run_v2_service.api.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}

# --- seed job: migrations, pipeline build and object indexing (run after each data change) -------
resource "google_cloud_run_v2_job" "seed" {
  name                = "${var.name}-seed"
  location            = var.region
  deletion_protection = false
  template {
    template {
      service_account = google_service_account.api.email
      max_retries     = 2
      containers {
        image   = local.api_image
        command = ["/app/backend/docker/pipeline-and-seed.sh"]
        resources {
          limits = { cpu = "1", memory = "1Gi" }
        }
        env {
          name  = "DATASET_ROOT"
          value = "/tmp/foundry"
        }
        env {
          name  = "ENVIRONMENT"
          value = "production"
        }
        env {
          name = "DATABASE_URL"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.this["database-url"].secret_id
              version = "latest"
            }
          }
        }
        env {
          name = "JWT_SECRET"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.this["jwt-secret"].secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }
  depends_on = [google_secret_manager_secret_iam_member.api_reads]
}
