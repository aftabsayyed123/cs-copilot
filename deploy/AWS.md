# Deploying to AWS (ECS Fargate + RDS + ElastiCache)

| Local (compose) | AWS |
|---|---|
| `api` container | ECS Fargate service behind an Application Load Balancer (HTTPS with an ACM certificate) |
| `worker` container | Second ECS service, same image, command `python -m app.worker`; scale on queue length |
| `postgres` | RDS for PostgreSQL 16 (Multi-AZ for production, automated backups) |
| `redis` | ElastiCache for Redis |
| `.env` | AWS Secrets Manager → injected as task environment variables |
| logs to stdout (JSON) | CloudWatch Logs; metric filters + alarms on `status >= 500` |

Steps
1. Push the image to ECR: `aws ecr create-repository --repository-name cs-copilot`, then `docker build`, `docker tag`, `docker push`.
2. Create RDS and ElastiCache in **private subnets**; only the ECS security group may reach ports 5432 / 6379.
3. Store `JWT_SECRET`, `DATABASE_URL`, `OPENAI_API_KEY` in Secrets Manager; the task role may read only those secrets.
4. Create two task definitions (api, worker) from the same image; the api one has the port mapping and `/health` health check.
5. ALB: listener 443 → target group (port 8000, health check `/health`); listener 80 redirects to 443.
6. Run `python -m app.seed` once as a one-off ECS task (demo data only).
7. Budget alert before you start; Fargate + RDS + ElastiCache cost money every hour they run. Tear down after the demo.
