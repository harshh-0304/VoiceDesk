"use client";

import { useEffect, useRef } from "react";

interface AudioVisualizerProps {
    isListening: boolean;
    isSpeaking: boolean;
    audioData?: number[];
}

export default function AudioVisualizer({
    isListening,
    isSpeaking,
    audioData,
}: AudioVisualizerProps) {
    const canvasRef = useRef<HTMLCanvasElement>(null);
    const isListeningRef = useRef(isListening);
    const isSpeakingRef = useRef(isSpeaking);
    const audioDataRef = useRef(audioData);

    useEffect(() => {
        isListeningRef.current = isListening;
    }, [isListening]);

    useEffect(() => {
        isSpeakingRef.current = isSpeaking;
    }, [isSpeaking]);

    useEffect(() => {
        audioDataRef.current = audioData;
    }, [audioData]);

    useEffect(() => {
        const canvas = canvasRef.current;
        if (!canvas) return;

        const ctx = canvas.getContext("2d");
        if (!ctx) return;

        const dpr = window.devicePixelRatio || 1;
        const displayWidth = 480;
        const displayHeight = 90;

        if (canvas.width !== displayWidth * dpr || canvas.height !== displayHeight * dpr) {
            canvas.width = displayWidth * dpr;
            canvas.height = displayHeight * dpr;
        }

        let animationId: number;
        let time = 0;

        const draw = () => {
            time += 0.05;
            const width = displayWidth;
            const height = displayHeight;
            const centerY = height / 2;
            const listening = isListeningRef.current;
            const speaking = isSpeakingRef.current;
            const freqs = audioDataRef.current;

            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
            ctx.clearRect(0, 0, width, height);
            ctx.lineCap = "round";

            let color = "rgba(107, 114, 128, 0.4)";
            if (listening) color = "rgba(168, 85, 247, 0.85)";
            if (speaking) color = "rgba(52, 211, 153, 0.85)";

            ctx.fillStyle = color;

            const bars = 48;
            const barWidth = 4;
            const spacing = 4;
            const totalWidth = bars * (barWidth + spacing);
            const startX = (width - totalWidth) / 2;

            for (let i = 0; i < bars; i++) {
                let barHeight = 4;

                if ((listening || speaking) && freqs && freqs.length > 0) {
                    const dataIndex = Math.floor((i / bars) * freqs.length);
                    const rawVal = freqs[dataIndex] || 0;
                    barHeight = 6 + (rawVal / 255) * (height * 0.7);
                    if (speaking) barHeight = Math.max(barHeight, 10 + Math.sin(time + i * 0.4) * 20);
                } else if (listening) {
                    const noise = Math.sin(time + i * 0.3) * 12;
                    barHeight = 8 + Math.abs(noise);
                } else {
                    barHeight = 4 + Math.sin(time + i * 0.4) * 2.5;
                }

                const x = startX + i * (barWidth + spacing);
                ctx.fillRect(x, centerY - barHeight / 2, barWidth, barHeight);
            }

            animationId = requestAnimationFrame(draw);
        };

        draw();

        return () => cancelAnimationFrame(animationId);
    }, []);

    return (
        <canvas
            ref={canvasRef}
            width={480}
            height={90}
            aria-hidden="true"
            className="w-full max-w-md h-24 block"
        />
    );
}
