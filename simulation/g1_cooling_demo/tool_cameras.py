"""Native tool-observation cameras shared by recording and independent replay."""
import mujoco
from sensor_rendering import depth_renderer


class HeadDepthCamera:
    """Native head depth only, with the same geometry mask as ToolCameras."""
    def __init__(self,model):
        self.depth=depth_renderer(model,480,640)
        self.option=mujoco.MjvOption();self.option.geomgroup[3]=0;self.option.sitegroup[:]=0

    def read(self,data):
        self.depth.update_scene(data,camera='head_depth',scene_option=self.option)
        return self.depth.render().copy()

    def close(self):self.depth.close()


class ToolCameras:
    def __init__(self,model,*,height=480,width=640):
        if (height,width) not in {(480,640),(720,1280)}:raise ValueError('Undeclared native RGB-D camera mode')
        self.rgb=mujoco.Renderer(model,height=height,width=width,max_geom=model.ngeom+1000)
        self.depth=depth_renderer(model,height,width)
        self.option=mujoco.MjvOption();self.option.geomgroup[3]=0;self.option.sitegroup[:]=0

    def read(self,data):
        self.rgb.update_scene(data,camera='head_rgb',scene_option=self.option)
        rgb=self.rgb.render().copy()
        self.depth.update_scene(data,camera='head_depth',scene_option=self.option)
        return dict(head_rgb=rgb,head_depth=self.depth.render().copy())

    def close(self):
        self.rgb.close();self.depth.close()
