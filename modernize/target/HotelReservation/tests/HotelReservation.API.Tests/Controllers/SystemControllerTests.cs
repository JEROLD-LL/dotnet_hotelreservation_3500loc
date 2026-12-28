using System.Reflection;
using HotelReservation.API.Controllers;
using HotelReservation.Application.Billing.Pdf;
using HotelReservation.Application.DTOs;
using HotelReservation.Application.Identity;
using HotelReservation.API.Tests.TestSupport;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Xunit;

namespace HotelReservation.API.Tests.Controllers;

public sealed class SystemControllerTests
{
    private const string ExpectedContentType = "text/html; charset=utf-8";

    private sealed class StubSessionContextService : ISessionContextService
    {
        private readonly SessionContextDto? _dto;
        private readonly Exception? _exception;

        public StubSessionContextService(SessionContextDto? dto, Exception? exception = null)
        {
            _dto = dto;
            _exception = exception;
        }

        public int CallCount { get; private set; }

        public SessionContextDto GetSessionContext()
        {
            CallCount++;
            if (_exception is not null)
            {
                throw _exception;
            }

            return _dto!;
        }
    }

    private sealed class RecordingRenderer : IInvoiceFolioRenderer
    {
        private readonly Exception? _exception;

        public RecordingRenderer(Exception? exception = null) => _exception = exception;

        public List<string?> ErrorMessages { get; } = new();

        public string RenderPrintFolio(InvoiceDetailDto detail, HotelReservation.Domain.Entities.Reservation reservation) =>
            throw new NotSupportedException();

        public string RenderErrorPage(string message)
        {
            ErrorMessages.Add(message);
            if (_exception is not null)
            {
                throw _exception;
            }

            return "<html>" + (message ?? "DEFAULT") + "</html>";
        }

        public int ForbiddenPageCalls { get; private set; }

        public string RenderForbiddenPage()
        {
            ForbiddenPageCalls++;
            if (_exception is not null)
            {
                throw _exception;
            }

            return "<html>FORBIDDEN</html>";
        }

        public int HelpPageCalls { get; private set; }

        public string RenderHelpPage()
        {
            HelpPageCalls++;
            if (_exception is not null)
            {
                throw _exception;
            }

            return "<html>HELP</html>";
        }
    }

    private static SystemController Create(StubSessionContextService session, IInvoiceFolioRenderer renderer) =>
        ControllerTestSupport.Attach(new SystemController(session, renderer));

    [Fact]
    public void Constructor_NullSessionContextService_ThrowsArgumentNullException()
    {
        var ex = Assert.Throws<ArgumentNullException>(() => new SystemController(null!, new RecordingRenderer()));
        Assert.Equal("sessionContextService", ex.ParamName);
    }

    [Fact]
    public void Constructor_NullRenderer_ThrowsArgumentNullException()
    {
        var ex = Assert.Throws<ArgumentNullException>(() =>
            new SystemController(new StubSessionContextService(new SessionContextDto(null, null, null)), null!));
        Assert.Equal("invoiceFolioRenderer", ex.ParamName);
    }

    [Fact]
    public void ErrorPage_PendingErrorMessage_RendersMessageAsHtml()
    {
        var renderer = new RecordingRenderer();
        var session = new StubSessionContextService(new SessionContextDto(null, null, "Room unavailable"));

        var result = Create(session, renderer).ErrorPage();

        Assert.Equal("<html>Room unavailable</html>", result.Content);
        Assert.Equal(ExpectedContentType, result.ContentType);
        Assert.Equal(new List<string?> { "Room unavailable" }, renderer.ErrorMessages);
        Assert.Equal(1, session.CallCount);
    }

    [Fact]
    public void ErrorPage_NoPendingError_PassesNullToRendererForDefaultMessage()
    {
        var renderer = new RecordingRenderer();
        var session = new StubSessionContextService(new SessionContextDto(null, "ok", null));

        var result = Create(session, renderer).ErrorPage();

        Assert.Single(renderer.ErrorMessages);
        Assert.Null(renderer.ErrorMessages[0]);
        Assert.Equal("<html>DEFAULT</html>", result.Content);
        Assert.Equal(ExpectedContentType, result.ContentType);
    }

    [Fact]
    public void ErrorPage_EmptyErrorMessage_ForwardsEmptyStringUnchanged()
    {
        var renderer = new RecordingRenderer();
        var session = new StubSessionContextService(new SessionContextDto(null, null, string.Empty));

        Create(session, renderer).ErrorPage();

        Assert.Equal(string.Empty, Assert.Single(renderer.ErrorMessages));
    }

    [Fact]
    public void ErrorPage_UsesSharedFolioRendererFake()
    {
        var session = new StubSessionContextService(new SessionContextDto(null, null, "boom"));

        var result = Create(session, new FakeFolioRenderer()).ErrorPage();

        Assert.Equal("ERROR:boom", result.Content);
    }

    [Fact]
    public void ErrorPage_SessionServiceThrows_PropagatesAndDoesNotRender()
    {
        var renderer = new RecordingRenderer();
        var session = new StubSessionContextService(null, new InvalidOperationException("session failed"));

        var ex = Assert.Throws<InvalidOperationException>(() => Create(session, renderer).ErrorPage());

        Assert.Equal("session failed", ex.Message);
        Assert.Empty(renderer.ErrorMessages);
    }

    [Fact]
    public void ErrorPage_RendererThrows_Propagates()
    {
        var renderer = new RecordingRenderer(new InvalidOperationException("render failed"));
        var session = new StubSessionContextService(new SessionContextDto(null, null, "x"));

        var ex = Assert.Throws<InvalidOperationException>(() => Create(session, renderer).ErrorPage());

        Assert.Equal("render failed", ex.Message);
    }

    [Fact]
    public void ErrorPage_Metadata_IsPublicGetErrorRoute()
    {
        var method = typeof(SystemController).GetMethod(nameof(SystemController.ErrorPage))!;

        var httpGet = method.GetCustomAttribute<HttpGetAttribute>();
        Assert.NotNull(httpGet);
        Assert.Equal("error", httpGet!.Template);
        Assert.NotNull(method.GetCustomAttribute<AllowAnonymousAttribute>());
        Assert.Equal(typeof(ContentResult), method.ReturnType);
        Assert.Null(typeof(SystemController).GetCustomAttribute<AuthorizeAttribute>());
    }

    [Fact]
    public void Forbidden_ReturnsRenderedHtmlWithHtmlContentType()
    {
        var renderer = new RecordingRenderer();
        var session = new StubSessionContextService(new SessionContextDto(null, null, null));

        var result = Create(session, renderer).Forbidden();

        Assert.Equal("<html>FORBIDDEN</html>", result.Content);
        Assert.Equal(ExpectedContentType, result.ContentType);
        Assert.Equal(1, renderer.ForbiddenPageCalls);
        Assert.Empty(renderer.ErrorMessages);
    }

    [Fact]
    public void Forbidden_DoesNotReadSessionContext()
    {
        var session = new StubSessionContextService(new SessionContextDto(null, null, "pending"));

        Create(session, new RecordingRenderer()).Forbidden();

        Assert.Equal(0, session.CallCount);
    }

    [Fact]
    public void Forbidden_UsesSharedFolioRendererFake()
    {
        var session = new StubSessionContextService(new SessionContextDto(null, null, null));

        var result = Create(session, new FakeFolioRenderer()).Forbidden();

        Assert.Equal("FORBIDDEN", result.Content);
    }

    [Fact]
    public void Forbidden_RendererThrows_Propagates()
    {
        var renderer = new RecordingRenderer(new InvalidOperationException("render failed"));
        var session = new StubSessionContextService(new SessionContextDto(null, null, null));

        var ex = Assert.Throws<InvalidOperationException>(() => Create(session, renderer).Forbidden());

        Assert.Equal("render failed", ex.Message);
        Assert.Equal(1, renderer.ForbiddenPageCalls);
    }

    [Fact]
    public void Forbidden_Metadata_IsAuthorizedGetForbiddenRoute()
    {
        var method = typeof(SystemController).GetMethod(nameof(SystemController.Forbidden))!;

        var httpGet = method.GetCustomAttribute<HttpGetAttribute>();
        Assert.NotNull(httpGet);
        Assert.Equal("forbidden", httpGet!.Template);
        Assert.NotNull(method.GetCustomAttribute<AuthorizeAttribute>());
        Assert.Null(method.GetCustomAttribute<AllowAnonymousAttribute>());
        Assert.Equal(typeof(ContentResult), method.ReturnType);
        Assert.Empty(method.GetParameters());

        var produces = method.GetCustomAttribute<ProducesAttribute>();
        Assert.NotNull(produces);
        Assert.Contains("text/html", produces!.ContentTypes);

        var statusCodes = method.GetCustomAttributes<ProducesResponseTypeAttribute>().Select(a => a.StatusCode).ToList();
        Assert.Contains(200, statusCodes);
        Assert.Contains(401, statusCodes);
        Assert.Contains(500, statusCodes);
    }

    [Fact]
    public void Help_ReturnsRenderedHtmlWithHtmlContentType()
    {
        var renderer = new RecordingRenderer();
        var session = new StubSessionContextService(new SessionContextDto(null, null, null));

        var result = Create(session, renderer).Help();

        Assert.Equal("<html>HELP</html>", result.Content);
        Assert.Equal(ExpectedContentType, result.ContentType);
        Assert.Equal(1, renderer.HelpPageCalls);
        Assert.Empty(renderer.ErrorMessages);
        Assert.Equal(0, renderer.ForbiddenPageCalls);
    }

    [Fact]
    public void Help_DoesNotReadSessionContext()
    {
        var session = new StubSessionContextService(new SessionContextDto(null, null, "pending"));

        Create(session, new RecordingRenderer()).Help();

        Assert.Equal(0, session.CallCount);
    }

    [Fact]
    public void Help_UsesSharedFolioRendererFake()
    {
        var session = new StubSessionContextService(new SessionContextDto(null, null, null));

        var result = Create(session, new FakeFolioRenderer()).Help();

        Assert.Equal("HELP", result.Content);
    }

    [Fact]
    public void Help_EachCallRendersAgain()
    {
        var renderer = new RecordingRenderer();
        var controller = Create(new StubSessionContextService(new SessionContextDto(null, null, null)), renderer);

        controller.Help();
        controller.Help();

        Assert.Equal(2, renderer.HelpPageCalls);
    }

    [Fact]
    public void Help_RendererThrows_Propagates()
    {
        var renderer = new RecordingRenderer(new InvalidOperationException("render failed"));
        var session = new StubSessionContextService(new SessionContextDto(null, null, null));

        var ex = Assert.Throws<InvalidOperationException>(() => Create(session, renderer).Help());

        Assert.Equal("render failed", ex.Message);
        Assert.Equal(1, renderer.HelpPageCalls);
    }

    [Fact]
    public void Help_Metadata_IsPublicGetHelpRoute()
    {
        var method = typeof(SystemController).GetMethod(nameof(SystemController.Help))!;

        var httpGet = method.GetCustomAttribute<HttpGetAttribute>();
        Assert.NotNull(httpGet);
        Assert.Equal("help", httpGet!.Template);
        Assert.NotNull(method.GetCustomAttribute<AllowAnonymousAttribute>());
        Assert.Null(method.GetCustomAttribute<AuthorizeAttribute>());
        Assert.Equal(typeof(ContentResult), method.ReturnType);
        Assert.Empty(method.GetParameters());

        var produces = method.GetCustomAttribute<ProducesAttribute>();
        Assert.NotNull(produces);
        Assert.Contains("text/html", produces!.ContentTypes);

        var statusCodes = method.GetCustomAttributes<ProducesResponseTypeAttribute>().Select(a => a.StatusCode).ToList();
        Assert.Contains(200, statusCodes);
        Assert.Contains(500, statusCodes);
    }

    [Fact]
    public void Controller_RouteTemplate_IsApiSystem()
    {
        var route = typeof(SystemController).GetCustomAttribute<RouteAttribute>();

        Assert.NotNull(route);
        Assert.Equal("api/system", route!.Template);
    }
}
