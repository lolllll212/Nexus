#ifndef NEXUS_WORLD_H
#define NEXUS_WORLD_H

#ifdef _WIN32
#define NW_API __declspec(dllexport)
#else
#define NW_API __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

typedef struct NWWorld NWWorld;

NW_API const char* nw_world_version(void);
NW_API NWWorld* nw_world_create(double arena_radius, int ray_count, double max_ray_range);
NW_API void nw_world_destroy(NWWorld* world);
NW_API int nw_world_add_obstacle(NWWorld* world, double x, double y, double z, double radius);
NW_API int nw_world_step(NWWorld* world, double linear_vel, double angular_vel, double dt_s);
NW_API int nw_world_get_state(
    const NWWorld* world,
    int* out_tick,
    double* out_pose4,
    double* out_rays,
    int max_rays
);
NW_API int nw_world_obstacle_count(const NWWorld* world);
NW_API int nw_world_get_obstacle(const NWWorld* world, int index, double* out_obs4);

#ifdef __cplusplus
}
#endif

#endif /* NEXUS_WORLD_H */
