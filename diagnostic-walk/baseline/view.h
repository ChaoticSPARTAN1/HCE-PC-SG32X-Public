#ifndef VIEW_H
#define VIEW_H
#include <stdint.h>
#include "raster.h"

enum { VIEW_POLYGON_CAPACITY=12, VIEW_TRIANGLE_CAPACITY=30 };
typedef enum { VIEW_OK=0, VIEW_INVALID, VIEW_RANGE, VIEW_EMPTY, VIEW_CAPACITY } ViewStatus;
typedef struct {int32_t x,y,z,attributes[4];} ViewVertex;
/* Coordinates and attributes are Q16.16; basis rows are Q2.30 right/up/forward. */
typedef struct {int32_t position[3],basis[9];} ViewCamera;
typedef struct {int32_t near_z,far_z,tan_x,tan_y;} ViewFrustum;
typedef struct {uint16_t x,y,width,height;} ViewViewport;
typedef struct {
    uint32_t tag;ViewCamera camera;ViewFrustum frustum;ViewViewport viewport;
    uint32_t focal_x_q16,focal_y_q16;
} ViewPrepared;
typedef struct {ViewVertex vertices[VIEW_POLYGON_CAPACITY];uint32_t count;} ViewPolygon;
typedef struct {RasterVertex raster;int32_t attributes[4];} ViewProjectedVertex;
typedef struct {ViewProjectedVertex vertices[3];} ViewProjectedTriangle;

ViewStatus view_prepare(const ViewCamera *camera,const ViewFrustum *frustum,const ViewViewport *viewport,ViewPrepared *out);
ViewStatus view_transform(const ViewPrepared *view,const ViewVertex *world,ViewVertex *out);
ViewStatus view_clip_triangle(const ViewPrepared *view,const ViewVertex camera_vertices[3],ViewPolygon *out);
ViewStatus view_project_vertex(const ViewPrepared *view,const ViewVertex *camera_vertex,int32_t nearest_z,ViewProjectedVertex *out);
/* Input is already transformed. Depth bands cover the entire clipped polygon;
   capacity is a per-input mathematical bound, never a scene polygon budget. */
ViewStatus view_project_triangle(const ViewPrepared *view,const ViewVertex camera_vertices[3],
                                 ViewProjectedTriangle *out,uint32_t capacity,uint32_t *count);
#endif
