module req_ack_unit (
    input  wire clk,
    input  wire rst_n,
    input  wire req,
    output reg  ack
);
    reg [2:0] delay_count;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            ack <= 1'b0;
            delay_count <= 3'd0;
        end else if (req) begin
            if (delay_count < 3'd4) begin
                delay_count <= delay_count + 3'd1;
                ack <= 1'b0;
            end else begin
                ack <= 1'b1;
            end
        end else begin
            ack <= 1'b0;
            delay_count <= 3'd0;
        end
    end
endmodule
