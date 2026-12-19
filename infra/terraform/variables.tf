variable "project_id" {
  description = "GCP project to deploy into."
  type        = string
}

variable "region" {
  description = "Region for Cloud Run and Artifact Registry."
  type        = string
  default     = "us-central1"
}

variable "name" {
  description = "Prefix for every resource."
  type        = string
  default     = "aml-investigations"
}

variable "api_image_tag" {
  description = "Tag of the API image pushed to the Artifact Registry repository this module creates."
  type        = string
  default     = "latest"
}

variable "web_origin" {
  description = "Public origin of the web app (for example the Vercel URL), allowed by the API's CORS policy."
  type        = string
}

variable "database_url" {
  description = "SQLAlchemy URL of the managed Postgres (for example Neon): postgresql+asyncpg://user:pass@host/db?ssl=require"
  type        = string
  sensitive   = true
}

variable "llm_mode" {
  description = "SAR drafting model access: replay (recorded responses, no API calls) or live."
  type        = string
  default     = "replay"
  validation {
    condition     = contains(["replay", "live"], var.llm_mode)
    error_message = "llm_mode must be replay or live."
  }
}

variable "max_instances" {
  description = "Upper bound on API instances (cost guardrail)."
  type        = number
  default     = 3
}
