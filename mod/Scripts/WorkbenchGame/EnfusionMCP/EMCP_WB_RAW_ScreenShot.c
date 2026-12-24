
// 2026/12/22 (Write Date)

class EMCP_WB_RAW_ScreenShotRequest : JsonApiStruct
{
    string path;

    void EMCP_WB_RAW_ScreenShotRequest()
    {
        RegV("path");
    }
}

class EMCP_WB_RAW_ScreenShotResponse : JsonApiStruct
{
    string status;
    string message;
    string path;
    bool success;

    void EMCP_WB_RAW_ScreenShotResponse()
    {
        RegV("status");
        RegV("message");
        RegV("path");
        RegV("success");
    }
}

// Called via NET API with APIFunc = "EMCP_WB_RAW_ScreenShot".
// MakeScreenshotRawData is asynchronous: "ok" means the capture was requested.
// The PNG appears at path once the engine calls OnRawScreenShot.
class EMCP_WB_RAW_ScreenShot : NetApiHandler
{
    protected static const int PENDING_TIMEOUT_MS = 5000;

    // Static because the callback can run after this handler is released.
    protected static string s_sPendingPath;
    protected static int s_iPendingSince;

    override JsonApiStruct GetRequest()
    {
        return new EMCP_WB_RAW_ScreenShotRequest();
    }

    override JsonApiStruct GetResponse(JsonApiStruct request)
    {
        EMCP_WB_RAW_ScreenShotRequest req = EMCP_WB_RAW_ScreenShotRequest.Cast(request);
        EMCP_WB_RAW_ScreenShotResponse resp = new EMCP_WB_RAW_ScreenShotResponse();
        resp.status = "error";

        if (!req || req.path == "")
        {
            resp.message = "path parameter required";
            return resp;
        }

        resp.path = req.path;

        // One capture at a time, so a callback cannot save to another request's path.
        if (s_sPendingPath != "" && System.GetTickCount() - s_iPendingSince < PENDING_TIMEOUT_MS)
        {
            resp.message = "Raw screenshot already in progress: " + s_sPendingPath;
            return resp;
        }

        resp.success = RawScreenShot(req.path);
        if (!resp.success)
        {
            resp.message = "Raw screenshot failed: " + req.path;
            return resp;
        }

        resp.status = "ok";
        resp.message = "Raw screenshot requested: " + req.path;
        return resp;
    }

    bool RawScreenShot(string path)
    {
        int width, height;

        WorldEditor worldEditor = Workbench.GetModule(WorldEditor);
        if (worldEditor && worldEditor.GetApi())
        {
            width = worldEditor.GetApi().GetScreenWidth();
            height = worldEditor.GetApi().GetScreenHeight();
        }
        
        if (width <= 0 || height <= 0)
        {
            Print("Raw screenshot has no valid resolution", LogLevel.ERROR);
            return false;
        }

        s_sPendingPath = path;
        s_iPendingSince = System.GetTickCount();
        System.MakeScreenshotRawData(OnRawScreenShot, 0, 0, width, height, width, height);
        return true;
    }

    // The pixel data is RGBA8. SavePixelRawData writes it in PNG format.
    protected static void OnRawScreenShot(PixelRawData data, int imageWidth, int imageHeight, int stride)
    {
        string path = s_sPendingPath;
        s_sPendingPath = "";

        if (!data || !Workbench.SavePixelRawData(path, data, imageWidth, imageHeight, stride))
        {
            Print("Raw screenshot failed: " + path, LogLevel.ERROR);
            return;
        }

        Print("Raw screenshot success: " + path);
    }
}
