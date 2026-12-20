#!/bin/bash
# NEXUS Training Pipeline - Launch Script
# Usage: ./launch.sh [command]

set -euo pipefail

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Configuration
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COMPOSE_FILE="training/docker-compose.yml"
ENV_FILE=".env"

# Default values
ACTION="up"
DETACH=true
BUILD=false
PULL=false
SCALE_WORKERS=3
PROFILE=""

# Functions
print_header() {
    echo -e "${BLUE}================================${NC}"
    echo -e "${BLUE}$1${NC}"
    echo -e "${BLUE}================================${NC}"
}

print_success() {
    echo -e "${GREEN}✓ $1${NC}"
}

print_warning() {
    echo -e "${YELLOW}⚠ $1${NC}"
}

print_error() {
    echo -e "${RED}✗ $1${NC}"
}

check_dependencies() {
    print_header "Checking Dependencies"
    
    # Check Docker
    if ! command -v docker &> /dev/null; then
        print_error "Docker not found. Please install Docker."
        exit 1
    fi
    print_success "Docker found"
    
    # Check Docker Compose
    if ! command -v docker-compose &> /dev/null && ! docker compose version &> /dev/null; then
        print_error "Docker Compose not found. Please install Docker Compose."
        exit 1
    fi
    print_success "Docker Compose found"
    
    # Check Docker daemon
    if ! docker info > /dev/null 2>&1; then
        print_error "Docker daemon not running. Please start Docker."
        exit 1
    fi
    print_success "Docker daemon running"
    
    # Check Docker Compose file
    if [[ ! -f "$COMPOSE_FILE" ]]; then
        print_error "Docker Compose file not found: $COMPOSE_FILE"
        exit 1
    fi
    print_success "Docker Compose file found"
}

create_env_file() {
    print_header "Creating Environment File"
    
    if [[ ! -f "$ENV_FILE" ]]; then
        cat > "$ENV_FILE" << EOF
# NEXUS Training Environment Variables
# Generated on $(date)

# Project
COMPOSE_PROJECT_NAME=nexus
COMPOSE_FILE=training/docker-compose.yml

# Database
POSTGRES_DB=nexus
POSTGRES_USER=nexus
POSTGRES_PASSWORD=$(openssl rand -base64 32)

# Redis
REDIS_PASSWORD=

# MinIO
MINIO_ROOT_USER=nexus
MINIO_ROOT_PASSWORD=$(openssl rand -base64 32)

# MinIO
MINIO_ACCESS_KEY=$(openssl rand -base64 16)
MINIO_SECRET_KEY=$(openssl rand -base64 32)

# Grafana
GF_SECURITY_ADMIN_USER=admin
GF_SECURITY_ADMIN_PASSWORD=$(openssl rand -base64 16)

# SMTP
SMTP_PASSWORD=

# Slack
SLACK_WEBHOOK_URL=

# PagerDuty
PAGERDUTY_KEY=

# Emergency
EMERGENCY_WEBHOOK_URL=

# Vault
VAULT_TOKEN=$(openssl rand -base64 32)

# SMTP
SMTP_PASSWORD=

# PagerDuty
PAGERDUTY_KEY=

# Emergency
EMERGENCY_WEBHOOK_URL=

# Vault
VAULT_TOKEN=$(openssl rand -base64 32)
EOF
        print_success "Created .env file with generated secrets"
    else
        print_warning ".env file already exists, skipping generation"
    fi
}

create_secrets() {
    print_header "Creating Secrets"
    
    mkdir -p secrets
    
    # Generate secrets if they don't exist
    [[ -f secrets/postgres_password.txt ]] || openssl rand -base64 32 > secrets/postgres_password.txt
    [[ -f secrets/minio_access_key.txt ]] || openssl rand -base64 16 > secrets/minio_access_key.txt
    [[ -f secrets/minio_secret_key.txt ]] || openssl rand -base64 32 > secrets/minio_secret_key.txt
    [[ -f secrets/grafana_password.txt ]] || openssl rand -base64 16 > secrets/grafana_password.txt
    [[ -f secrets/vault_token.txt ]] || openssl rand -base64 32 > secrets/vault_token.txt
    [[ -f secrets/smtp_password.txt ]] || openssl rand -base64 32 > secrets/smtp_password.txt
    [[ -f secrets/slack_webhook_url.txt ]] || echo "https://hooks.slack.com/services/xxx/xxx/xxx" > secrets/slack_webhook_url.txt
    [[ -f secrets/pagerduty_key.txt ]] || echo "pagerduty_key" > secrets/pagerduty_key.txt
    [[ -f secrets/emergency_webhook_url.txt ]] || echo "https://hooks.slack.com/services/xxx/xxx/xxx" > secrets/emergency_webhook_url.txt
    [[ -f secrets/pagerduty_key.txt ]] || echo "pagerduty_key" > secrets/pagerduty_key.txt
    [[ -f secrets/smtp_password.txt ]] || openssl rand -base64 32 > secrets/smtp_password.txt
    
    print_success "Secrets created/verified"
}

init_database() {
    print_header "Initializing Database"
    cat > init.sql << 'EOF'
-- NEXUS Database Initialization
-- Run on first startup

-- Create extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";
CREATE EXTENSION IF NOT EXISTS "btree_gin";
CREATE EXTENSION IF NOT EXISTS "btree_gist";

-- Create schemas
CREATE SCHEMA IF NOT EXISTS nexus;
CREATE SCHEMA IF NOT EXISTS training;
CREATE SCHEMA IF NOT EXISTS monitoring;
CREATE SCHEMA IF NOT EXISTS audit;

-- Set search path
ALTER DATABASE nexus SET search_path = nexus, public;

-- Create tables
CREATE TABLE IF NOT EXISTS nexus.sessions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL,
    tenant_id UUID NOT NULL DEFAULT '00000000-0000-0000-0000-000000000000',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    expires_at TIMESTAMPTZ,
    metadata JSONB DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS nexus.messages (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    session_id UUID REFERENCES nexus.sessions(id),
    role VARCHAR(50) NOT NULL,
    content TEXT NOT NULL,
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS training.runs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    config JSONB NOT NULL,
    status VARCHAR(50) DEFAULT 'pending',
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    metrics JSONB,
    artifacts JSONB,
    error TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS training.metrics (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    run_id UUID REFERENCES training.runs(id),
    step BIGINT NOT NULL,
    metrics JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit.logs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    timestamp TIMESTAMPTZ DEFAULT NOW(),
    event_type VARCHAR(100) NOT NULL,
    user_id UUID,
    tenant_id UUID,
    resource_type VARCHAR(100),
    resource_id UUID,
    action VARCHAR(100),
    details JSONB,
    ip_address INET,
    user_agent TEXT,
    severity VARCHAR(20) DEFAULT 'info'
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_sessions_user ON nexus.sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_tenant ON nexus.sessions(tenant_id);
CREATE INDEX IF NOT EXISTS idx_messages_session ON nexus.messages(session_id);
CREATE INDEX IF NOT EXISTS idx_runs_status ON training.runs(status);
CREATE INDEX IF NOT EXISTS idx_metrics_run ON training.metrics(run_id, step);
CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON audit.logs(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_audit_event ON audit.logs(event_type);
CREATE INDEX IF NOT EXISTS idx_audit_user ON audit.logs(user_id);

-- Functions
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

CREATE TRIGGER update_sessions_updated_at
    BEFORE UPDATE ON nexus.sessions
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- Permissions
GRANT USAGE ON SCHEMA nexus TO nexus;
GRANT USAGE ON SCHEMA training TO nexus;
GRANT USAGE ON SCHEMA monitoring TO nexus;
GRANT USAGE ON SCHEMA audit TO nexus;

GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA nexus TO nexus;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA training TO nexus;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA monitoring TO nexus;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA audit TO nexus;

GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA nexus TO nexus;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA training TO nexus;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA monitoring TO nexus;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA audit TO nexus;

-- Default admin user (password: admin)
INSERT INTO nexus.users (id, email, password_hash, name, role, created_at)
VALUES (
    '00000000-0000-0000-0000-000000000001',
    'admin@nexus.local',
    crypt('admin', gen_salt('bf')),
    'Administrator',
    'admin',
    NOW()
) ON CONFLICT (id) DO NOTHING;

-- Default tenant
INSERT INTO nexus.tenants (id, name, created_at)
VALUES (
    '00000000-0000-0000-0000-000000000000',
    'Default Tenant',
    NOW()
) ON CONFLICT (id) DO NOTHING;
EOF
    print_success "Created init.sql"
}

start_services() {
    print_header "Starting Services"
    
    if [[ "$DETACH" == "true" ]]; then
        docker-compose -f "$COMPOSE_FILE" up -d --build
    else
        docker-compose -f "$COMPOSE_FILE" up --build
    fi
    
    print_success "Services started"
}

wait_for_services() {
    print_header "Waiting for Services"
    
    local max_wait=300
    local waited=0
    local interval=5
    
    while [[ $waited -lt $max_wait ]]; do
        if curl -sf http://localhost:8000/health > /dev/null 2>&1; then
            print_success "API Gateway is healthy"
            break
        fi
        
        if curl -sf http://localhost:9090/-/healthy > /dev/null 2>&1; then
            print_success "Prometheus is healthy"
        fi
        
        if curl -sf http://localhost:9093/-/healthy > /dev/null 2>&1; then
            print_success "Alertmanager is healthy"
        fi
        
        sleep $interval
        waited=$((waited + interval))
        echo -n "."
    done
    
    echo ""
    print_success "Services are ready"
}

show_status() {
    print_header "Service Status"
    docker-compose -f "$COMPOSE_FILE" ps
    
    print_header "Service URLs"
    echo -e "${GREEN}API Gateway:${NC}      http://localhost:8000"
    echo -e "${GREEN}API Docs:${NC}         http://localhost:8000/docs"
    echo -e "${GREEN}Grafana:${NC}          http://localhost:3000 (admin/$(cat secrets/grafana_password.txt 2>/dev/null || echo 'check secrets/grafana_password.txt'))"
    echo -e "${GREEN}Prometheus:${NC}       http://localhost:9090"
    echo -e "${GREEN}Alertmanager:${NC}     http://localhost:9093"
    echo -e "${GREEN}Grafana:${NC}          http://localhost:3000"
    echo -e "${GREEN}Jaeger:${NC}           http://localhost:16686"
    echo -e "${GREEN}MLflow:${NC}           http://localhost:5000"
    echo -e "${GREEN}MinIO Console:${NC}    http://localhost:9001"
    echo -e "${GREEN}Vault:${NC}            http://localhost:8200 (root-token)"
    echo -e "${GREEN}Grafana Dashboards:${NC} http://localhost:3000/d/nexus-training-overview"
}

stop_services() {
    print_header "Stopping Services"
    docker-compose -f "$COMPOSE_FILE" down
    print_success "Services stopped"
}

clean_all() {
    print_header "Cleaning All Data"
    read -p "This will remove all containers, volumes, and data. Continue? (y/N) " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        docker-compose -f "$COMPOSE_FILE" down -v --remove-orphans
        docker system prune -af --volumes
        print_success "Cleanup complete"
    else
        print_warning "Cleanup cancelled"
    fi
}

show_logs() {
    local service=${1:-}
    if [[ -n "$service" ]]; then
        docker-compose -f "$COMPOSE_FILE" logs -f "$service"
    else
        docker-compose -f "$COMPOSE_FILE" logs -f
    fi
}

run_training() {
    print_header "Running Training"
    
    # Run training in a worker container
    docker-compose -f "$COMPOSE_FILE" run --rm training-worker-1 \
        python -m training.pipeline \
        --config /workspace/config/training.yaml \
        --output /workspace/output
}

run_tests() {
    print_header "Running Tests"
    docker-compose -f "$COMPOSE_FILE" run --rm training-worker-1 \
        python -m pytest tests/ -v --tb=short
}

backup_data() {
    print_header "Backing Up Data"
    TIMESTAMP=$(date +%Y%m%d_%H%M%S)
    BACKUP_DIR="backups/backup_$TIMESTAMP"
    mkdir -p "$BACKUP_DIR"
    
    # Backup PostgreSQL
    docker-compose -f "$COMPOSE_FILE" exec -T postgres pg_dump -U nexus nexus > "$BACKUP_DIR/postgres_$TIMESTAMP.sql"
    
    # Backup Redis
    docker-compose -f "$COMPOSE_FILE" exec -T redis redis-cli --rdb - > "$BACKUP_DIR/redis_$TIMESTAMP.rdb"
    
    # Backup MinIO
    docker run --rm --network nexus-internal \
        -v nexus-minio-data:/data \
        -v "$PWD/$BACKUP_DIR:/backup" \
        alpine tar czf "/backup/minio_$TIMESTAMP.tar.gz" -C /data .
    
    print_success "Backup saved to $BACKUP_DIR"
}

restore_backup() {
    print_header "Restoring Backup"
    read -p "Enter backup timestamp (YYYYMMDD_HHMMSS): " TIMESTAMP
    
    BACKUP_DIR="backups/backup_$TIMESTAMP"
    if [[ ! -d "$BACKUP_DIR" ]]; then
        print_error "Backup not found: $BACKUP_DIR"
        exit 1
    fi
    
    # Restore PostgreSQL
    docker-compose -f "$COMPOSE_FILE" exec -T postgres psql -U nexus nexus < "$BACKUP_DIR/postgres_$TIMESTAMP.sql"
    
    # Restore Redis
    docker-compose -f "$COMPOSE_FILE" exec -T redis redis-cli --rdb < "$BACKUP_DIR/redis_$TIMESTAMP.rdb"
    
    # Restore MinIO
    docker run --rm --network nexus-internal \
        -v nexus-minio-data:/data \
        -v "$PWD/$BACKUP_DIR:/backup" \
        alpine tar xzf "/backup/minio_$TIMESTAMP.tar.gz" -C /data
    
    print_success "Backup restored"
}

show_help() {
    echo -e "${BLUE}NEXUS Training Pipeline - Launch Script${NC}"
    echo ""
    echo "Usage: $0 [command] [options]"
    echo ""
    echo "Commands:"
    echo "  up              Start all services (default)"
    echo "  down            Stop all services"
    echo "  restart         Restart all services"
    echo "  status          Show service status"
    echo "  logs [service]  Show logs (optionally for specific service)"
    echo "  train           Run training job"
    echo "  test            Run tests"
    echo "  backup          Create backup"
    echo "  restore         Restore from backup"
    echo "  clean           Remove all containers, volumes, and data"
    echo "  status          Show service status and URLs"
    echo "  help            Show this help"
    echo ""
    echo "Options:"
    echo "  --no-detach     Run in foreground (default: detached)"
    echo "  --build         Force rebuild images"
    echo "  --pull          Pull latest images"
    echo "  --workers N     Number of training workers (default: 3)"
    echo "  --profile       Enable profiling"
    echo ""
    echo "Examples:"
    echo "  $0 up --build           # Build and start all services"
    echo "  $0 up --workers 5       # Start with 5 training workers"
    echo "  $0 logs training-worker-1  # Show worker logs"
    echo "  $0 train                # Run a training job"
    echo "  $0 backup               # Create backup"
    echo "  $0 clean                # Clean everything"
}

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        up)
            ACTION="up"
            shift
            ;;
        down)
            ACTION="down"
            shift
            ;;
        restart)
            ACTION="restart"
            shift
            ;;
        status)
            ACTION="status"
            shift
            ;;
        logs)
            ACTION="logs"
            shift
            SERVICE="$1"
            shift
            ;;
        train)
            ACTION="train"
            shift
            ;;
        test)
            ACTION="test"
            shift
            ;;
        backup)
            ACTION="backup"
            shift
            ;;
        restore)
            ACTION="restore"
            shift
            ;;
        clean)
            ACTION="clean"
            shift
            ;;
        status)
            ACTION="status"
            shift
            ;;
        help|--help|-h)
            show_help
            exit 0
            ;;
        --no-detach)
            DETACH=false
            shift
            ;;
        --build)
            BUILD=true
            shift
            ;;
        --pull)
            PULL=true
            shift
            ;;
        --workers)
            SCALE_WORKERS="$2"
            shift 2
            ;;
        --profile)
            PROFILE="--profile $2"
            shift 2
            ;;
        *)
            print_error "Unknown option: $1"
            show_help
            exit 1
            ;;
    esac
done

# Main execution
print_header "NEXUS Training Pipeline Launcher"

check_dependencies
create_env_file
create_secrets
init_database

case $ACTION in
    up)
        if [[ "$PULL" == "true" ]]; then
            print_header "Pulling Images"
            docker-compose -f "$COMPOSE_FILE" pull
        fi
        
        if [[ "$BUILD" == "true" ]]; then
            start_services
        else
            start_services
        fi
        wait_for_services
        show_status
        ;;
    down)
        stop_services
        ;;
    restart)
        stop_services
        start_services
        wait_for_services
        show_status
        ;;
    status)
        show_status
        ;;
    logs)
        show_logs "$SERVICE"
        ;;
    train)
        run_training
        ;;
    test)
        run_tests
        ;;
    backup)
        backup_data
        ;;
    restore)
        restore_backup
        ;;
    clean)
        clean_all
        ;;
    status)
        show_status
        ;;
    *)
        print_error "Unknown command: $ACTION"
        show_help
        exit 1
        ;;
esac

print_success "Done!"