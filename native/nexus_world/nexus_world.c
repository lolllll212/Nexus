#include "nexus_world.h"

#include <math.h>
#include <stdlib.h>

#define NW_MAX_OBSTACLES 128
#define NW_MAX_RAYS 64
#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

typedef struct {
    double x;
    double y;
    double z;
    double radius;
} NWObstacle;

struct NWWorld {
    int tick;
    double x;
    double y;
    double z;
    double yaw_rad;
    double arena_radius;
    double max_ray_range;
    int ray_count;
    int obstacle_count;
    NWObstacle obstacles[NW_MAX_OBSTACLES];
};

static double clampd(double v, double lo, double hi) {
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

static double raycast_distance(const NWWorld* w, double ox, double oy, double angle) {
    double dx = cos(angle);
    double dy = sin(angle);
    double best = w->max_ray_range;

    /* Circular arena wall */
    double b = ox * dx + oy * dy;
    double c = ox * ox + oy * oy - w->arena_radius * w->arena_radius;
    double disc = b * b - c;
    if (disc >= 0.0) {
        double t_wall = -b + sqrt(disc);
        if (t_wall >= 0.0 && t_wall < best) {
            best = t_wall;
        }
    }

    /* Spherical obstacles projected onto XY plane */
    for (int i = 0; i < w->obstacle_count; ++i) {
        const NWObstacle* obs = &w->obstacles[i];
        double fx = ox - obs->x;
        double fy = oy - obs->y;
        double ob = fx * dx + fy * dy;
        double oc = fx * fx + fy * fy - obs->radius * obs->radius;
        double odisc = ob * ob - oc;
        if (odisc >= 0.0) {
            double t_hit = -ob - sqrt(odisc);
            if (t_hit >= 0.0 && t_hit < best) {
                best = t_hit;
            }
        }
    }
    return best < 0.0 ? 0.0 : best;
}

const char* nw_world_version(void) {
    return "1.0.0-c99";
}

NWWorld* nw_world_create(double arena_radius, int ray_count, double max_ray_range) {
    NWWorld* w = (NWWorld*)calloc(1, sizeof(NWWorld));
    if (!w) return NULL;
    w->arena_radius = arena_radius < 2.0 ? 2.0 : arena_radius;
    w->max_ray_range = max_ray_range < 1.0 ? 1.0 : max_ray_range;
    if (ray_count < 4) ray_count = 4;
    if (ray_count > NW_MAX_RAYS) ray_count = NW_MAX_RAYS;
    w->ray_count = ray_count;

    /* Default obstacles matching DeterministicSpatialArena reference */
    nw_world_add_obstacle(w, 4.0, 0.0, 0.0, 0.8);
    nw_world_add_obstacle(w, -3.5, 2.5, 0.0, 1.0);
    return w;
}

void nw_world_destroy(NWWorld* world) {
    free(world);
}

int nw_world_add_obstacle(NWWorld* world, double x, double y, double z, double radius) {
    if (!world || world->obstacle_count >= NW_MAX_OBSTACLES) return -1;
    NWObstacle* obs = &world->obstacles[world->obstacle_count++];
    obs->x = x;
    obs->y = y;
    obs->z = z;
    obs->radius = radius < 0.05 ? 0.05 : radius;
    return world->obstacle_count - 1;
}

int nw_world_step(NWWorld* world, double linear_vel, double angular_vel, double dt_s) {
    if (!world) return -1;
    double dt = clampd(dt_s, 0.01, 1.0);
    double yaw = world->yaw_rad + angular_vel * dt;
    double nx = world->x + cos(yaw) * linear_vel * dt;
    double ny = world->y + sin(yaw) * linear_vel * dt;
    double dist = hypot(nx, ny);
    double limit = world->arena_radius - 0.5;
    if (dist > limit && dist > 0.0) {
        nx = nx * (limit / dist);
        ny = ny * (limit / dist);
    }
    world->x = nx;
    world->y = ny;
    world->yaw_rad = yaw;
    world->tick += 1;
    return world->tick;
}

int nw_world_get_state(
    const NWWorld* world,
    int* out_tick,
    double* out_pose4,
    double* out_rays,
    int max_rays
) {
    if (!world) return -1;
    if (out_tick) *out_tick = world->tick;
    if (out_pose4) {
        out_pose4[0] = world->x;
        out_pose4[1] = world->y;
        out_pose4[2] = world->z;
        out_pose4[3] = world->yaw_rad;
    }
    int count = world->ray_count;
    if (out_rays && max_rays > 0) {
        int n = count < max_rays ? count : max_rays;
        for (int i = 0; i < n; ++i) {
            double ang = world->yaw_rad + (2.0 * M_PI * (double)i / (double)count);
            out_rays[i] = raycast_distance(world, world->x, world->y, ang);
        }
        return n;
    }
    return count;
}

int nw_world_obstacle_count(const NWWorld* world) {
    return world ? world->obstacle_count : 0;
}

int nw_world_get_obstacle(const NWWorld* world, int index, double* out_obs4) {
    if (!world || !out_obs4 || index < 0 || index >= world->obstacle_count) return -1;
    const NWObstacle* obs = &world->obstacles[index];
    out_obs4[0] = obs->x;
    out_obs4[1] = obs->y;
    out_obs4[2] = obs->z;
    out_obs4[3] = obs->radius;
    return 0;
}
