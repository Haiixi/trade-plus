package com.tradepulse.agent.service;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.net.URI;

import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;

import com.tradepulse.web.ApiException;

class AgentWebBrowseServiceTest {

    @Test
    void unwrapDuckDuckGoRedirect_extractsUddg() {
        String href =
                "https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fpath%3Fq%3D1&rut=abc";
        assertEquals("https://example.com/path?q=1", AgentWebBrowseService.unwrapDuckDuckGoRedirect(href));
    }

    @Test
    void htmlToText_stripsTagsAndScripts() {
        String html =
                "<html><head><title>Hi</title><script>evil()</script></head>"
                        + "<body><h1>Hello</h1><p>World &amp; friends</p></body></html>";
        String text = AgentWebBrowseService.htmlToText(html);
        assertTrue(text.contains("Hello"));
        assertTrue(text.contains("World & friends"));
        assertTrue(!text.contains("evil"));
        assertTrue(!text.contains("<"));
    }

    @Test
    void validatePublicHttpUrl_rejectsLocalhost() {
        ApiException ex =
                assertThrows(
                        ApiException.class,
                        () -> AgentWebBrowseService.validatePublicHttpUrl("http://localhost/secret"));
        assertEquals(HttpStatus.BAD_REQUEST, ex.getHttpStatus());
    }

    @Test
    void validatePublicHttpUrl_rejectsPrivateIp() {
        ApiException ex =
                assertThrows(
                        ApiException.class,
                        () -> AgentWebBrowseService.validatePublicHttpUrl("http://127.0.0.1/"));
        assertEquals(HttpStatus.BAD_REQUEST, ex.getHttpStatus());
    }

    @Test
    void validatePublicHttpUrl_acceptsPublicHttps() {
        URI uri = AgentWebBrowseService.validatePublicHttpUrl("https://example.com/a");
        assertEquals("example.com", uri.getHost());
    }
}
