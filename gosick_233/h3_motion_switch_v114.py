"""Plugin registration for the v1.14 frontend motion-refiner controller."""


class H3MotionBlurSwitchV114:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "一采高动态减少模糊": ("BOOLEAN", {"default": False, "label_on": "开", "label_off": "关"}),
            "二采高动态减少模糊": ("BOOLEAN", {"default": False, "label_on": "开", "label_off": "关"}),
        }}

    RETURN_TYPES = ()
    FUNCTION = "control"
    CATEGORY = "gosick_233/MiniMax H3 v1.14"
    DESCRIPTION = "控制一采、二采 H3 Sigma Refiner 的启用或旁路。"

    def control(self, **kwargs):
        # The browser marks this node virtual and applies modes to the refiners.
        return ()


NODE_CLASS_MAPPINGS = {"gosick_233_H3MotionBlurSwitchV114": H3MotionBlurSwitchV114}
NODE_DISPLAY_NAME_MAPPINGS = {"gosick_233_H3MotionBlurSwitchV114": "高动态减少模糊开关"}
