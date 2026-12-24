
// 2026/12/12 (Write Date)

class EMCP_WB_Basic_ScreenShotRequest : JsonApiStruct
{
    string path;

    void EMCP_WB_Basic_ScreenShotRequest()
    {
        RegV("path");
    }
}

class EMCP_WB_Basic_ScreenShotResponse : JsonApiStruct
{
    string status;
    string message;
    string path;
    bool success;

    void EMCP_WB_Basic_ScreenShotResponse()
    {
        RegV("status");
        RegV("message");
        RegV("path");
        RegV("success");
    }
}

// Called via NET API with APIFunc = "EMCP_WB_Basic_ScreenShot".
class EMCP_WB_Basic_ScreenShot : NetApiHandler
{
    override JsonApiStruct GetRequest()
    {
        return new EMCP_WB_Basic_ScreenShotRequest();
    }

    override JsonApiStruct GetResponse(JsonApiStruct request)
    {
        EMCP_WB_Basic_ScreenShotRequest req = EMCP_WB_Basic_ScreenShotRequest.Cast(request);
        EMCP_WB_Basic_ScreenShotResponse resp = new EMCP_WB_Basic_ScreenShotResponse();
        resp.status = "error";

        if (!req || req.path == "")
        {
            resp.message = "path parameter required";
            return resp;
        }

        resp.path = req.path;
        resp.success = BasicScreenShot(req.path);
        if (!resp.success)
        {
            resp.message = "Screenshot failed: " + req.path;
            return resp;
        }

        resp.status = "ok";
        resp.message = "Screenshot captured: " + req.path;
        return resp;
    }

    bool BasicScreenShot(string path)
    {
        // Require an explicit screenshot save path.
        if (path == "")
        {
            Print("Screenshot path is empty", LogLevel.ERROR);
            return false;
        }

        // The Python wb_vision tool passes a temporary BMP path here and
        // converts the captured pixels to the requested NPY file.
        if (!System.MakeScreenshot(path))
        {
            Print("Screenshot failed: " + path, LogLevel.ERROR);
            return false;
        }

        Print("Screenshot success: " + path);
        return true;
    }
}
