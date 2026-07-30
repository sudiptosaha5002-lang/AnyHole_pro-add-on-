bl_info = {
    "name": "AnyHole Pro",
    "author": "Sudipto Saha",
    "version": (4, 1, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Sidebar > Hole Tools",
    "description": "Interactive deep-piercing click-to-cut and internal hole puncher.",
    "category": "Mesh",
}

import bpy
import bmesh
import math
import bpy_extras
from mathutils import Vector, Matrix

# ------------------------------------------------------------------------
#    Settings & Properties
# ------------------------------------------------------------------------

class AnyHoleSettings(bpy.types.PropertyGroup):
    shape: bpy.props.EnumProperty(
        name="Hole Shape",
        items=[
            ('CIRCLE', "Circle", "Circular hole"),
            ('SQUARE', "Square / Box", "Square hole"),
            ('HEXAGON', "Hexagon", "6-sided hole"),
            ('OCTAGON', "Octagon", "8-sided hole"),
            ('CUSTOM', "Custom Object", "Use any custom modeled/drawn shape"),
        ],
        default='CIRCLE'
    )
    custom_cutter: bpy.props.PointerProperty(
        type=bpy.types.Object, 
        name="Custom Shape",
        description="Pick the object you want to use as your custom cutter shape"
    )
    
    size: bpy.props.FloatProperty(name="Radius / Scale", default=0.5, min=0.001, max=100.0, unit='LENGTH')
    depth: bpy.props.FloatProperty(name="Extra Depth", default=5.0, min=0.01, max=100.0, unit='LENGTH')
    segments: bpy.props.IntProperty(name="Smoothness", default=32, min=3, max=128)
    
    inset: bpy.props.FloatProperty(name="Inset Margin", default=0.0, min=-10.0, max=10.0, unit='LENGTH')
    offset_z: bpy.props.FloatProperty(name="Z Offset", default=0.0, min=-10.0, max=10.0, unit='LENGTH')
    bevel: bpy.props.FloatProperty(name="Bevel", default=0.0, min=0.0, max=2.0, unit='LENGTH')
    
    solver: bpy.props.EnumProperty(
        name="Solver",
        items=[('EXACT', "Exact Precision", ""), ('FAST', "Fast Performance", "")],
        default='EXACT'
    )
    keep_cutter: bpy.props.BoolProperty(name="Keep Live Cutter", default=True)


# ------------------------------------------------------------------------
#    Geometry Generator with Deep-Piercing Support
# ------------------------------------------------------------------------

def build_cutter_bmesh(shape, size, segments, depth, inset, offset_z, bevel):
    bm = bmesh.new()
    effective_size = max(0.001, size + inset)
    profile_verts = []
    
    if shape == 'CIRCLE':
        for i in range(segments):
            angle = (2 * math.pi * i) / segments
            x = math.cos(angle) * effective_size
            y = math.sin(angle) * effective_size
            profile_verts.append(bm.verts.new((x, y, offset_z)))
    elif shape == 'SQUARE':
        s = effective_size
        profile_verts = [
            bm.verts.new((-s, -s, offset_z)), bm.verts.new((s, -s, offset_z)),
            bm.verts.new((s, s, offset_z)), bm.verts.new((-s, s, offset_z))
        ]
    elif shape == 'HEXAGON':
        for i in range(6):
            angle = (2 * math.pi * i) / 6
            profile_verts.append(bm.verts.new((math.cos(angle) * effective_size, math.sin(angle) * effective_size, offset_z)))
    elif shape == 'OCTAGON':
        for i in range(8):
            angle = (2 * math.pi * i) / 8
            profile_verts.append(bm.verts.new((math.cos(angle) * effective_size, math.sin(angle) * effective_size, offset_z)))

    if not profile_verts:
        bm.free()
        return None

    face = bm.faces.new(profile_verts)
    extruded = bmesh.ops.extrude_face_region(bm, geom=[face])
    verts_extruded = [v for v in extruded['geom'] if isinstance(v, bmesh.types.BMVert)]
    
    half_depth = depth / 2.0
    for v in bm.verts:
        if v in verts_extruded:
            v.co.z += half_depth
        else:
            v.co.z -= half_depth

    if bevel > 0.001:
        edges = [e for e in bm.edges]
        bmesh.ops.bevel(bm, geom=edges, offset=bevel, segments=2, profile=0.5)

    bm.normal_update()
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    
    mesh = bpy.data.meshes.new("AnyHole_Cutter_Data")
    bm.to_mesh(mesh)
    bm.free()
    return mesh


# ------------------------------------------------------------------------
#    Execution Engine
# ------------------------------------------------------------------------

def apply_hole(context, target_obj, location, normal):
    settings = context.scene.anyhole_settings
    
    # Automatically scale depth based on target object's overall dimensions to guarantee clean go-through
    obj_dimensions = target_obj.dimensions
    auto_depth = max(obj_dimensions.x, obj_dimensions.y, obj_dimensions.z) * 2.5 + settings.depth

    z_axis = normal.normalized()
    rot_quat = z_axis.to_track_quat('Z', 'Y')
    transform = Matrix.Translation(location) @ rot_quat.to_matrix().to_4x4()

    coll = bpy.data.collections.get("AnyHole_Cutters")
    if not coll:
        coll = bpy.data.collections.new("AnyHole_Cutters")
        context.scene.collection.children.link(coll)
        coll.hide_viewport = True
        coll.hide_render = True

    if settings.shape == 'CUSTOM' and settings.custom_cutter:
        cutter_obj = settings.custom_cutter.copy()
        cutter_obj.data = settings.custom_cutter.data.copy()
        cutter_obj.name = f"CustomHole_{settings.custom_cutter.name}"
        cutter_obj.scale = (settings.size, settings.size, auto_depth)
    else:
        cutter_mesh = build_cutter_bmesh(settings.shape, settings.size, settings.segments, auto_depth, settings.inset, settings.offset_z, settings.bevel)
        cutter_obj = bpy.data.objects.new(f"Hole_{settings.shape}", cutter_mesh)

    coll.objects.link(cutter_obj)
    cutter_obj.matrix_world = transform

    mod = target_obj.modifiers.new(name=f"ExactHole_{bpy.app.timers}", type='BOOLEAN')
    mod.operation = 'DIFFERENCE'
    mod.object = cutter_obj
    mod.solver = settings.solver

    cutter_obj.display_type = 'WIRE'
    cutter_obj.parent = target_obj
    cutter_obj.matrix_parent_inverse = target_obj.matrix_world.inverted()

    if not settings.keep_cutter:
        bpy.ops.object.modifier_apply(modifier=mod.name)
        bpy.data.objects.remove(cutter_obj, do_unlink=True)


class MESH_OT_anyhole_interactive(bpy.types.Operator):
    bl_idname = "mesh.anyhole_interactive"
    bl_label = "Punch Hole"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.active_object and context.active_object.type == 'MESH'

    def invoke(self, context, event):
        self.target_obj = context.active_object

        if context.mode == 'EDIT_MESH':
            bm = bmesh.from_edit_mesh(self.target_obj.data)
            sel_faces = [f for f in bm.faces if f.select]
            
            if not sel_faces:
                self.report({'WARNING'}, "Select a face first to cut a hole!")
                return {'CANCELLED'}

            center_local = sum([f.calc_center_bounds() for f in sel_faces], Vector()) / len(sel_faces)
            normal_local = sum([f.normal for f in sel_faces], Vector()) / len(sel_faces)
            normal_local.normalize()

            center_world = self.target_obj.matrix_world @ center_local
            normal_world = self.target_obj.matrix_world.to_3x3() @ normal_local

            bpy.ops.object.mode_set(mode='OBJECT')
            apply_hole(context, self.target_obj, center_world, normal_world)
            bpy.ops.object.mode_set(mode='EDIT')
            
            self.report({'INFO'}, "Punched hole at selection.")
            return {'FINISHED'}

        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set("CLICK TO PUNCH: Left-click anywhere (outside or inside) to pierce hole. Right-click to cancel.")
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            region = context.region
            rv3d = context.region_data
            coord = event.mouse_region_x, event.mouse_region_y
            
            view_vector = bpy_extras.view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
            ray_origin = bpy_extras.view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
            
            matrix_inv = self.target_obj.matrix_world.inverted()
            ray_origin_obj = matrix_inv @ ray_origin
            ray_target_obj = matrix_inv @ (ray_origin + view_vector * 1000)
            ray_direction_obj = ray_target_obj - ray_origin_obj
            
            success, location, normal, face_index = self.target_obj.ray_cast(ray_origin_obj, ray_direction_obj)
            
            if success:
                loc_world = self.target_obj.matrix_world @ location
                norm_world = self.target_obj.matrix_world.to_3x3() @ normal
                apply_hole(context, self.target_obj, loc_world, norm_world)
                self.report({'INFO'}, "Hole punched successfully!")
            else:
                self.report({'WARNING'}, "Missed target surface. Click closer to the geometry.")
            
            context.workspace.status_text_set(None)
            return {'FINISHED'}
            
        elif event.type in {'RIGHTMOUSE', 'ESC'}:
            context.workspace.status_text_set(None)
            self.report({'INFO'}, "Cancelled.")
            return {'CANCELLED'}
            
        return {'PASS_THROUGH'}


# ------------------------------------------------------------------------
#    UI Panel
# ------------------------------------------------------------------------

class VIEW3D_PT_anyhole_pro_v4(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Hole Tools'
    bl_label = "AnyHole Pro v4.1"

    def draw(self, context):
        layout = self.layout
        
        if not hasattr(context.scene, "anyhole_settings"):
            layout.label(text="Please re-enable add-on", icon='ERROR')
            return
            
        settings = context.scene.anyhole_settings
        obj = context.active_object

        if not obj or obj.type != 'MESH':
            layout.box().label(text="Select a Mesh Object first!", icon='ERROR')
            return

        box_shape = layout.box()
        box_shape.label(text="1. Shape Setup", icon='MESH_CYLINDER')
        box_shape.prop(settings, "shape", text="")
        
        if settings.shape == 'CUSTOM':
            box_shape.prop(settings, "custom_cutter", icon='EYEDROPPER')
        
        col_shape = box_shape.column(align=True)
        col_shape.prop(settings, "size")
        if settings.shape in ('CIRCLE', 'OCTAGON'):
            col_shape.prop(settings, "segments")
        col_shape.prop(settings, "depth", text="Depth Padding")

        box_adj = layout.box()
        box_adj.label(text="2. Options", icon='MOD_BEVEL')
        col_adj = box_adj.column(align=True)
        col_adj.prop(settings, "inset")
        col_adj.prop(settings, "offset_z")
        col_adj.prop(settings, "bevel")
        
        layout.separator()
        
        row_solver = layout.row(align=True)
        row_solver.prop(settings, "solver", text="")
        row_solver.prop(settings, "keep_cutter", text="", icon='OUTLINER_OB_MESH')

        layout.separator()

        row = layout.row()
        row.scale_y = 2.0
        row.operator(MESH_OT_anyhole_interactive.bl_idname, text="CLICK TO PUNCH HOLE", icon='MOUSE_LMB')
        
        layout.separator()
        
        if context.mode == 'EDIT_MESH':
            layout.label(text="Mode: Edit (Punches at Selection)", icon='EDITMODE_HLT')
        else:
            layout.label(text="Mode: Object (Click anywhere/inside)", icon='OBJECT_DATA')


# ------------------------------------------------------------------------
#    Registration
# ------------------------------------------------------------------------

classes = (
    AnyHoleSettings,
    MESH_OT_anyhole_interactive,
    VIEW3D_PT_anyhole_pro_v4,
)

def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.anyhole_settings = bpy.props.PointerProperty(type=AnyHoleSettings)

def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    if hasattr(bpy.types.Scene, "anyhole_settings"):
        del bpy.types.Scene.anyhole_settings

if __name__ == "__main__":
    register()