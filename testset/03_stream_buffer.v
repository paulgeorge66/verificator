module stream_buffer (
    input clk,
    input rst_n,
    input ready,
    output reg valid,
    output reg [7:0] data
);
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            valid <= 1'b0;
            data <= 8'h0;
        end else begin
            valid <= 1'b1;
            data <= data + 1'b1; // Bug: data changes every cycle regardless of 'ready'
        end
    end
endmodule
